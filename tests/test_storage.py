"""Tests for the SQLite ledger. Each test uses its own temporary database."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

import src.storage as storage
from src.config import Thresholds
from src.contracts import BY_SYMBOL
from src.engine import ContractSignal, Label
from src.fetcher import COLUMNS, FIELD_MAP
from src.macro import CrossPair, MacroReadout, Regime
from src.storage import Ledger, LedgerError, ledger_path_for

XAU = BY_SYMBOL["XAU"].code
ES = BY_SYMBOL["ES"].code
D1, D2, D3 = date(2026, 11, 3), date(2026, 11, 10), date(2026, 11, 17)
NOW = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
LATER = NOW + timedelta(hours=5)


def thresholds(source: str) -> Thresholds:
    return Thresholds(
        window_weeks=26, unwind_low=30, unwind_low_prior=20, unwind_high=70,
        unwind_high_prior=80, extreme_high=95, extreme_low=5, comm_flag_low=20,
        comm_flag_high=80, trend_min=25, trend_max=75, source=source,
    )


def snapshot_frame(days=(D1, D2), codes=(XAU, ES)) -> pd.DataFrame:
    rows = []
    for day in days:
        for code in codes:
            rows.append(
                {
                    "report_date": pd.Timestamp(day),
                    "code": code,
                    "symbol": "XAU" if code == XAU else "ES",
                    "noncomm_long": 1000,
                    "noncomm_short": 400,
                    "comm_long": 800,
                    "comm_short": 900,
                    "open_interest": 5000,
                }
            )
    frame = pd.DataFrame(rows, columns=COLUMNS)
    for column in FIELD_MAP.values():
        frame[column] = frame[column].astype("Int64")
    return frame


def signal(symbol: str, label: Label | None, day: date = D2, **kwargs) -> ContractSignal:
    return ContractSignal(
        symbol=symbol, code=BY_SYMBOL[symbol].code, report_date=day, label=label, **kwargs
    )


def readout(day: date, regime: Regime = Regime.MIXED, **kwargs) -> MacroReadout:
    values = {"evidence": (), "cross_pairs": (), "caveats": ()}
    values.update(kwargs)
    return MacroReadout(report_date=day, regime=regime, **values)


def query(path: Path, sql: str) -> list[tuple]:
    connection = sqlite3.connect(path)
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


@pytest.fixture
def db(tmp_path: Path):
    with Ledger(tmp_path / "ledger.db") as ledger:
        yield ledger


def record(db: Ledger, day: date, regime: Regime = Regime.MIXED, **label_kwargs) -> None:
    labels = {"XAU": Label.NEUTRAL, "ES": Label.NEUTRAL, **label_kwargs}
    db.record_week(
        snapshot_frame(days=(day,)),
        [signal(symbol, label, day) for symbol, label in labels.items()],
        readout(day, regime),
        source="socrata",
        fetched_at=NOW,
        thresholds=thresholds("example"),
        scored_at=NOW,
    )


# ------------------------------------------------------------------- schema
def test_new_ledger_has_the_three_tables_and_a_version(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "ledger.db"
    with Ledger(path):
        pass
    tables = {r[0] for r in query(path, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"cot_snapshots", "weekly_signals", "weekly_regimes"} <= tables
    assert query(path, "PRAGMA user_version") == [(storage.SCHEMA_VERSION,)]


def test_a_newer_schema_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "ledger.db"
    connection = sqlite3.connect(path)
    connection.execute(f"PRAGMA user_version = {storage.SCHEMA_VERSION + 1}")
    connection.commit()
    connection.close()
    with pytest.raises(LedgerError, match="schema version"):
        Ledger(path)


def test_data_survives_closing_and_reopening(tmp_path: Path) -> None:
    path = tmp_path / "ledger.db"
    with Ledger(path) as first:
        record(first, D1, Regime.RISK_OFF)
    with Ledger(path) as second:
        assert second.latest_report_date() == D1
        assert second.regime_for(D1).regime == Regime.RISK_OFF.value


# ---------------------------------------------------------------- snapshots
def test_snapshots_are_stored_with_their_source(db: Ledger) -> None:
    assert db.upsert_snapshots(snapshot_frame(), source="zip", fetched_at=NOW) == 4
    rows = query(db.path, "SELECT report_date, code, noncomm_long, source FROM cot_snapshots ORDER BY 1, 2")
    assert rows[0] == ("2026-11-03", XAU, 1000, "zip")
    assert len(rows) == 4


def test_snapshot_codes_keep_their_leading_zero(db: Ledger) -> None:
    db.upsert_snapshots(snapshot_frame(), source="socrata", fetched_at=NOW)
    assert (XAU,) in query(db.path, "SELECT DISTINCT code FROM cot_snapshots")
    assert XAU.startswith("0")


def test_missing_values_are_stored_as_null(db: Ledger) -> None:
    frame = snapshot_frame()
    frame.loc[0, "comm_long"] = pd.NA
    db.upsert_snapshots(frame, source="socrata", fetched_at=NOW)
    assert query(db.path, "SELECT comm_long FROM cot_snapshots WHERE report_date='2026-11-03' AND code='%s'" % XAU) == [(None,)]


def test_snapshot_upsert_is_idempotent_and_updates_changed_values(db: Ledger) -> None:
    db.upsert_snapshots(snapshot_frame(), source="socrata", fetched_at=NOW)
    revised = snapshot_frame()
    revised["noncomm_long"] = revised["noncomm_long"] + 50
    db.upsert_snapshots(revised, source="zip", fetched_at=LATER)

    assert db.row_counts()["cot_snapshots"] == 4
    rows = query(db.path, "SELECT DISTINCT noncomm_long, source FROM cot_snapshots")
    assert rows == [(1050, "zip")]


def test_a_snapshot_without_a_report_date_is_refused(db: Ledger) -> None:
    frame = snapshot_frame()
    frame.loc[0, "report_date"] = pd.NaT
    with pytest.raises(LedgerError, match="no report date"):
        db.upsert_snapshots(frame, source="socrata", fetched_at=NOW)
    assert db.row_counts()["cot_snapshots"] == 0


# ------------------------------------------------------------------ signals
def test_signals_round_trip(db: Ledger) -> None:
    sig = signal(
        "XAU", Label.EXTREME_LONG, spec_net=963, comm_net=-12, wow_flow=83,
        spec_index=100.0, comm_index=12.5, prior_spec_index=97.5,
        comm_divergence=True, sign_mismatch=False, notes=("a note", "another"),
    )
    db.upsert_signals([sig], thresholds_source="example", scored_at=NOW)
    (stored,) = db.signals_for(D2)
    assert stored.label == "EXTREME LONG" and stored.gate == 2
    assert (stored.spec_net, stored.comm_net, stored.wow_flow) == (963, -12, 83)
    assert (stored.spec_index, stored.comm_index, stored.prior_spec_index) == (100.0, 12.5, 97.5)
    assert stored.comm_divergence is True and stored.sign_mismatch is False
    assert stored.notes == ("a note", "another")
    assert stored.thresholds_source == "example"


def test_an_unscored_contract_is_stored_with_a_null_label(db: Ledger) -> None:
    db.upsert_signals([signal("XAU", None, notes=("blocked",))], thresholds_source="example", scored_at=NOW)
    (stored,) = db.signals_for(D2)
    assert stored.label is None and stored.gate is None and stored.notes == ("blocked",)


def test_signal_upsert_is_idempotent_and_rescoring_overwrites(db: Ledger) -> None:
    db.upsert_signals([signal("XAU", Label.NEUTRAL)], thresholds_source="example", scored_at=NOW)
    db.upsert_signals([signal("XAU", Label.BULLISH_TREND)], thresholds_source="local", scored_at=LATER)
    assert db.row_counts()["weekly_signals"] == 1
    (stored,) = db.signals_for(D2)
    assert stored.label == "BULLISH TREND" and stored.thresholds_source == "local"


def test_signals_come_back_in_contract_order(db: Ledger) -> None:
    db.upsert_signals(
        [signal("ES", Label.NEUTRAL), signal("JPY", Label.NEUTRAL), signal("XAU", Label.NEUTRAL)],
        thresholds_source="example",
        scored_at=NOW,
    )
    assert [s.symbol for s in db.signals_for(D2)] == ["JPY", "XAU", "ES"]


# ------------------------------------------------------------------ regimes
def test_regime_round_trip(db: Ledger) -> None:
    pairs = (CrossPair("EUR", "JPY", Label.BULLISH_TREND, Label.BEARISH_UNWIND),)
    db.upsert_regime(
        readout(D2, Regime.RISK_OFF, evidence=("XAU: BULLISH TREND",), caveats=("careful",), cross_pairs=pairs),
        thresholds_source="example",
        scored_at=NOW,
    )
    stored = db.regime_for(D2)
    assert stored.regime == "RISK-OFF / INSURANCE BID"
    assert stored.evidence == ("XAU: BULLISH TREND",)
    assert stored.caveats == ("careful",)
    assert stored.cross_pairs == (("EUR", "JPY", "BULLISH TREND", "BEARISH UNWIND"),)


def test_regime_upsert_is_idempotent(db: Ledger) -> None:
    db.upsert_regime(readout(D2, Regime.MIXED), thresholds_source="example", scored_at=NOW)
    db.upsert_regime(readout(D2, Regime.GROWTH), thresholds_source="example", scored_at=LATER)
    assert db.row_counts()["weekly_regimes"] == 1
    assert db.regime_for(D2).regime == Regime.GROWTH.value


def test_unknown_week_has_no_regime(db: Ledger) -> None:
    assert db.regime_for(D1) is None
    assert db.latest_report_date() is None


# --------------------------------------------------------------- record_week
def test_record_week_writes_all_three_tables_and_is_idempotent(db: Ledger) -> None:
    record(db, D2)
    record(db, D2)
    assert db.row_counts() == {"cot_snapshots": 2, "weekly_signals": 2, "weekly_regimes": 1}


def test_record_week_is_all_or_nothing(db: Ledger, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(Ledger, "_write_regime", boom)
    with pytest.raises(RuntimeError):
        record(db, D2)
    assert db.row_counts() == {"cot_snapshots": 0, "weekly_signals": 0, "weekly_regimes": 0}


# -------------------------------------------------------------- transitions
def test_regime_history_marks_changes(db: Ledger) -> None:
    record(db, D1, Regime.MIXED)
    record(db, D2, Regime.RISK_OFF)
    record(db, D3, Regime.RISK_OFF)
    history = db.regime_history()
    assert [(h.report_date, h.previous, h.current, h.changed) for h in history] == [
        (D1, None, "MIXED", False),
        (D2, "MIXED", "RISK-OFF / INSURANCE BID", True),
        (D3, "RISK-OFF / INSURANCE BID", "RISK-OFF / INSURANCE BID", False),
    ]


def test_regime_history_limit_keeps_true_previous_regimes(db: Ledger) -> None:
    record(db, D1, Regime.MIXED)
    record(db, D2, Regime.GROWTH)
    record(db, D3, Regime.GROWTH)
    last_two = db.regime_history(limit=2)
    assert [h.report_date for h in last_two] == [D2, D3]
    assert last_two[0].previous == "MIXED" and last_two[0].changed


def test_previous_regime_skips_gaps(db: Ledger) -> None:
    record(db, D1, Regime.GROWTH)
    record(db, D3, Regime.MIXED)
    assert db.previous_regime(D2).report_date == D1
    assert db.previous_regime(D3).regime == Regime.GROWTH.value
    assert db.previous_regime(D1) is None


def test_label_changes_lists_only_what_moved(db: Ledger) -> None:
    record(db, D1, XAU=Label.BULLISH_TREND, ES=Label.NEUTRAL)
    record(db, D2, XAU=Label.BULLISH_TREND, ES=Label.BEARISH_TREND)
    changes = db.label_changes(D2)
    assert [(c.symbol, c.previous, c.current) for c in changes] == [
        ("ES", "NEUTRAL", "BEARISH TREND")
    ]


def test_label_changes_without_a_previous_week_is_empty(db: Ledger) -> None:
    record(db, D1)
    assert db.label_changes(D1) == []


def test_a_contract_that_loses_its_label_counts_as_a_change(db: Ledger) -> None:
    record(db, D1, XAU=Label.BULLISH_TREND)
    db.upsert_signals([signal("XAU", None, D2), signal("ES", Label.NEUTRAL, D2)], thresholds_source="example", scored_at=NOW)
    assert [(c.symbol, c.previous, c.current) for c in db.label_changes(D2)] == [
        ("XAU", "BULLISH TREND", None)
    ]


# ---------------------------------------------- public / private separation
def test_example_results_go_to_the_public_ledger_and_others_to_the_private_one() -> None:
    assert ledger_path_for(thresholds("example")) == storage.PUBLIC_LEDGER
    assert ledger_path_for(thresholds("local")) == storage.PRIVATE_LEDGER
    assert ledger_path_for(thresholds("/some/other.toml")) == storage.PRIVATE_LEDGER
    assert storage.PUBLIC_LEDGER != storage.PRIVATE_LEDGER


def test_the_public_ledger_refuses_results_from_other_thresholds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    public = tmp_path / "ledger.db"
    monkeypatch.setattr(storage, "PUBLIC_LEDGER", public)
    with Ledger(public) as ledger:
        with pytest.raises(LedgerError, match="Refusing"):
            ledger.upsert_signals([signal("XAU", Label.NEUTRAL)], thresholds_source="local", scored_at=NOW)
        with pytest.raises(LedgerError, match="Refusing"):
            ledger.upsert_regime(readout(D2), thresholds_source="local", scored_at=NOW)
        with pytest.raises(LedgerError, match="Refusing"):
            ledger.record_week(
                snapshot_frame(days=(D2,)), [signal("XAU", Label.NEUTRAL)], readout(D2),
                source="socrata", fetched_at=NOW, thresholds=thresholds("local"),
            )
        assert ledger.row_counts() == {"cot_snapshots": 0, "weekly_signals": 0, "weekly_regimes": 0}
        ledger.upsert_signals([signal("XAU", Label.NEUTRAL)], thresholds_source="example", scored_at=NOW)
        assert ledger.row_counts()["weekly_signals"] == 1


def test_other_ledger_files_accept_any_thresholds(db: Ledger) -> None:
    db.upsert_signals([signal("XAU", Label.NEUTRAL)], thresholds_source="local", scored_at=NOW)
    assert db.row_counts()["weekly_signals"] == 1
