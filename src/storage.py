"""SQLite ledger: idempotent weekly persistence of snapshots, signals and regimes.

Three tables, all keyed so that re-running a week updates its rows instead of
adding duplicates:

* ``cot_snapshots``  one row per contract per report date (raw positions)
* ``weekly_signals`` one row per contract per report date (label and metrics)
* ``weekly_regimes`` one row per report date (macro regime)

Regime transitions are not stored twice: they are read by comparing each stored
week with the week before it.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Sequence

import pandas as pd

from src.config import Thresholds
from src.contracts import CONTRACTS
from src.engine import ContractSignal
from src.macro import MacroReadout

SCHEMA_VERSION = 1
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
PUBLIC_LEDGER = DATA_DIR / "ledger.db"
PRIVATE_LEDGER = DATA_DIR / "ledger.local.db"
PUBLIC_THRESHOLDS_SOURCE = "example"

SNAPSHOT_COLUMNS = (
    "report_date", "code", "symbol", "noncomm_long", "noncomm_short",
    "comm_long", "comm_short", "open_interest", "source", "fetched_at",
)
SIGNAL_COLUMNS = (
    "report_date", "code", "symbol", "label", "gate", "spec_net", "comm_net",
    "wow_flow", "spec_index", "comm_index", "prior_spec_index",
    "comm_divergence", "sign_mismatch", "notes", "thresholds_source", "scored_at",
)
REGIME_COLUMNS = (
    "report_date", "regime", "evidence", "caveats", "cross_pairs",
    "thresholds_source", "scored_at",
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS cot_snapshots (
    report_date   TEXT    NOT NULL,
    code          TEXT    NOT NULL,
    symbol        TEXT    NOT NULL,
    noncomm_long  INTEGER,
    noncomm_short INTEGER,
    comm_long     INTEGER,
    comm_short    INTEGER,
    open_interest INTEGER,
    source        TEXT    NOT NULL,
    fetched_at    TEXT    NOT NULL,
    PRIMARY KEY (report_date, code)
);
CREATE TABLE IF NOT EXISTS weekly_signals (
    report_date       TEXT    NOT NULL,
    code              TEXT    NOT NULL,
    symbol            TEXT    NOT NULL,
    label             TEXT,
    gate              INTEGER,
    spec_net          INTEGER,
    comm_net          INTEGER,
    wow_flow          INTEGER,
    spec_index        REAL,
    comm_index        REAL,
    prior_spec_index  REAL,
    comm_divergence   INTEGER NOT NULL DEFAULT 0,
    sign_mismatch     INTEGER NOT NULL DEFAULT 0,
    notes             TEXT    NOT NULL DEFAULT '[]',
    thresholds_source TEXT    NOT NULL,
    scored_at         TEXT    NOT NULL,
    PRIMARY KEY (report_date, code)
);
CREATE TABLE IF NOT EXISTS weekly_regimes (
    report_date       TEXT PRIMARY KEY,
    regime            TEXT NOT NULL,
    evidence          TEXT NOT NULL DEFAULT '[]',
    caveats           TEXT NOT NULL DEFAULT '[]',
    cross_pairs       TEXT NOT NULL DEFAULT '[]',
    thresholds_source TEXT NOT NULL,
    scored_at         TEXT NOT NULL
);
"""


def _upsert_sql(table: str, columns: Sequence[str], keys: Sequence[str]) -> str:
    placeholders = ", ".join("?" for _ in columns)
    updates = ", ".join(f"{c} = excluded.{c}" for c in columns if c not in keys)
    return (
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT({', '.join(keys)}) DO UPDATE SET {updates}"
    )


UPSERT_SNAPSHOT = _upsert_sql("cot_snapshots", SNAPSHOT_COLUMNS, ("report_date", "code"))
UPSERT_SIGNAL = _upsert_sql("weekly_signals", SIGNAL_COLUMNS, ("report_date", "code"))
UPSERT_REGIME = _upsert_sql("weekly_regimes", REGIME_COLUMNS, ("report_date",))


class LedgerError(RuntimeError):
    """The ledger cannot be opened or a write was refused."""


@dataclass(frozen=True)
class StoredSignal:
    report_date: date
    symbol: str
    code: str
    label: str | None
    gate: int | None
    spec_net: int | None
    comm_net: int | None
    wow_flow: int | None
    spec_index: float | None
    comm_index: float | None
    prior_spec_index: float | None
    comm_divergence: bool
    sign_mismatch: bool
    notes: tuple[str, ...]
    thresholds_source: str


@dataclass(frozen=True)
class StoredRegime:
    report_date: date
    regime: str
    evidence: tuple[str, ...]
    caveats: tuple[str, ...]
    cross_pairs: tuple[tuple[str, str, str, str], ...]
    thresholds_source: str


@dataclass(frozen=True)
class RegimeChange:
    """One stored week and the regime before it. ``changed`` is False for the first week."""

    report_date: date
    previous: str | None
    current: str
    changed: bool


@dataclass(frozen=True)
class LabelChange:
    """A contract whose label differs from the previous stored week."""

    symbol: str
    previous: str | None
    current: str | None


def ledger_path_for(thresholds: Thresholds) -> Path:
    """The public ledger for the shipped example thresholds, the private one otherwise."""
    if thresholds.source == PUBLIC_THRESHOLDS_SOURCE:
        return PUBLIC_LEDGER
    return PRIVATE_LEDGER


def check_ledger_destination(path: Path | str, thresholds_source: str) -> None:
    """Raise LedgerError if results from these thresholds may not go to ``path``."""
    if (
        Path(path).resolve() == PUBLIC_LEDGER.resolve()
        and thresholds_source != PUBLIC_THRESHOLDS_SOURCE
    ):
        raise LedgerError(
            "Refusing to write results from non-example thresholds into the public "
            f"ledger. Use {PRIVATE_LEDGER.name} instead (see ledger_path_for)."
        )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.isoformat()


def _int(value: object) -> int | None:
    return None if pd.isna(value) else int(value)  # type: ignore[arg-type]


class Ledger:
    """A SQLite file holding the weekly history. Use it as a context manager."""

    def __init__(self, path: Path | str = PUBLIC_LEDGER) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    def _init_schema(self) -> None:
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            self._conn.close()
            raise LedgerError(
                f"{self.path.name} uses schema version {version}; this code understands "
                f"up to {SCHEMA_VERSION}."
            )
        self._conn.executescript(SCHEMA)
        self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self._conn.commit()

    # ------------------------------------------------------------------ writes
    def record_week(
        self,
        frame: pd.DataFrame,
        signals: Sequence[ContractSignal],
        readout: MacroReadout,
        *,
        source: str,
        fetched_at: datetime,
        thresholds: Thresholds,
        scored_at: datetime | None = None,
    ) -> None:
        """Write one week's snapshots, signals and regime in a single transaction.

        Running it again for the same week updates the rows; nothing is duplicated.
        If any part fails, none of it is kept.
        """
        moment = scored_at or _now()
        with self._conn:
            self._write_snapshots(frame, source, fetched_at)
            self._write_signals(signals, thresholds.source, moment)
            self._write_regime(readout, thresholds.source, moment)

    def upsert_snapshots(
        self, frame: pd.DataFrame, *, source: str, fetched_at: datetime | None = None
    ) -> int:
        """Store raw positions. Returns the number of rows written."""
        with self._conn:
            return self._write_snapshots(frame, source, fetched_at or _now())

    def upsert_signals(
        self,
        signals: Sequence[ContractSignal],
        *,
        thresholds_source: str,
        scored_at: datetime | None = None,
    ) -> int:
        """Store contract signals. Returns the number of rows written."""
        with self._conn:
            return self._write_signals(signals, thresholds_source, scored_at or _now())

    def upsert_regime(
        self,
        readout: MacroReadout,
        *,
        thresholds_source: str,
        scored_at: datetime | None = None,
    ) -> None:
        """Store one week's macro regime."""
        with self._conn:
            self._write_regime(readout, thresholds_source, scored_at or _now())

    def _guard_public(self, thresholds_source: str) -> None:
        check_ledger_destination(self.path, thresholds_source)

    def _write_snapshots(self, frame: pd.DataFrame, source: str, fetched_at: datetime) -> int:
        stamp = _iso(fetched_at)
        rows = []
        for row in frame.itertuples(index=False):
            if pd.isna(row.report_date):
                raise LedgerError(f"A {row.symbol} row has no report date.")
            rows.append(
                (
                    row.report_date.date().isoformat(),
                    str(row.code),
                    str(row.symbol),
                    _int(row.noncomm_long),
                    _int(row.noncomm_short),
                    _int(row.comm_long),
                    _int(row.comm_short),
                    _int(row.open_interest),
                    source,
                    stamp,
                )
            )
        self._conn.executemany(UPSERT_SNAPSHOT, rows)
        return len(rows)

    def _write_signals(
        self, signals: Sequence[ContractSignal], thresholds_source: str, scored_at: datetime
    ) -> int:
        self._guard_public(thresholds_source)
        stamp = _iso(scored_at)
        rows = [
            (
                s.report_date.isoformat(),
                s.code,
                s.symbol,
                s.label.value if s.label else None,
                s.gate,
                s.spec_net,
                s.comm_net,
                s.wow_flow,
                s.spec_index,
                s.comm_index,
                s.prior_spec_index,
                int(s.comm_divergence),
                int(s.sign_mismatch),
                json.dumps(list(s.notes)),
                thresholds_source,
                stamp,
            )
            for s in signals
        ]
        self._conn.executemany(UPSERT_SIGNAL, rows)
        return len(rows)

    def _write_regime(
        self, readout: MacroReadout, thresholds_source: str, scored_at: datetime
    ) -> None:
        self._guard_public(thresholds_source)
        pairs = [
            [p.long, p.short, p.long_label.value, p.short_label.value]
            for p in readout.cross_pairs
        ]
        self._conn.execute(
            UPSERT_REGIME,
            (
                readout.report_date.isoformat(),
                readout.regime.value,
                json.dumps(list(readout.evidence)),
                json.dumps(list(readout.caveats)),
                json.dumps(pairs),
                thresholds_source,
                _iso(scored_at),
            ),
        )

    # ------------------------------------------------------------------- reads
    def latest_report_date(self) -> date | None:
        row = self._conn.execute("SELECT MAX(report_date) FROM weekly_regimes").fetchone()
        return date.fromisoformat(row[0]) if row[0] else None

    def row_counts(self) -> dict[str, int]:
        return {
            table: self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("cot_snapshots", "weekly_signals", "weekly_regimes")
        }

    def signals_for(self, report_date: date) -> list[StoredSignal]:
        rows = self._conn.execute(
            "SELECT * FROM weekly_signals WHERE report_date = ?", (report_date.isoformat(),)
        ).fetchall()
        order = {c.symbol: i for i, c in enumerate(CONTRACTS)}
        stored = [_stored_signal(row) for row in rows]
        return sorted(stored, key=lambda s: order.get(s.symbol, len(order)))

    def regime_for(self, report_date: date) -> StoredRegime | None:
        row = self._conn.execute(
            "SELECT * FROM weekly_regimes WHERE report_date = ?", (report_date.isoformat(),)
        ).fetchone()
        return _stored_regime(row) if row else None

    def previous_regime(self, report_date: date) -> StoredRegime | None:
        """The most recent stored regime before ``report_date``."""
        row = self._conn.execute(
            "SELECT * FROM weekly_regimes WHERE report_date < ? "
            "ORDER BY report_date DESC LIMIT 1",
            (report_date.isoformat(),),
        ).fetchone()
        return _stored_regime(row) if row else None

    def regime_history(self, limit: int | None = None) -> list[RegimeChange]:
        """Every stored week with the regime before it, oldest first.

        With ``limit``, only the latest weeks are returned, but each still shows
        its true previous regime.
        """
        rows = self._conn.execute(
            "SELECT report_date, regime FROM weekly_regimes ORDER BY report_date"
        ).fetchall()
        history: list[RegimeChange] = []
        previous: str | None = None
        for row in rows:
            current = row["regime"]
            history.append(
                RegimeChange(
                    report_date=date.fromisoformat(row["report_date"]),
                    previous=previous,
                    current=current,
                    changed=previous is not None and previous != current,
                )
            )
            previous = current
        if limit is not None and limit > 0:
            return history[-limit:]
        return history

    def label_changes(self, report_date: date) -> list[LabelChange]:
        """Contracts whose label differs from the previous stored week."""
        current = {s.symbol: s.label for s in self.signals_for(report_date)}
        earlier = self._conn.execute(
            "SELECT MAX(report_date) FROM weekly_signals WHERE report_date < ?",
            (report_date.isoformat(),),
        ).fetchone()[0]
        if not current or earlier is None:
            return []
        previous = {s.symbol: s.label for s in self.signals_for(date.fromisoformat(earlier))}
        return [
            LabelChange(symbol, previous.get(symbol), label)
            for symbol, label in current.items()
            if previous.get(symbol) != label
        ]


def _stored_signal(row: sqlite3.Row) -> StoredSignal:
    return StoredSignal(
        report_date=date.fromisoformat(row["report_date"]),
        symbol=row["symbol"],
        code=row["code"],
        label=row["label"],
        gate=row["gate"],
        spec_net=row["spec_net"],
        comm_net=row["comm_net"],
        wow_flow=row["wow_flow"],
        spec_index=row["spec_index"],
        comm_index=row["comm_index"],
        prior_spec_index=row["prior_spec_index"],
        comm_divergence=bool(row["comm_divergence"]),
        sign_mismatch=bool(row["sign_mismatch"]),
        notes=tuple(json.loads(row["notes"])),
        thresholds_source=row["thresholds_source"],
    )


def _stored_regime(row: sqlite3.Row) -> StoredRegime:
    return StoredRegime(
        report_date=date.fromisoformat(row["report_date"]),
        regime=row["regime"],
        evidence=tuple(json.loads(row["evidence"])),
        caveats=tuple(json.loads(row["caveats"])),
        cross_pairs=tuple(tuple(pair) for pair in json.loads(row["cross_pairs"])),  # type: ignore[misc]
        thresholds_source=row["thresholds_source"],
    )
