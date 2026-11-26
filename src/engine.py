"""COT metrics and the four decision gates.

Pure computation: positions and thresholds in, signals out. No network, files
or database. Each week is scored from its own trailing window, so any past week
can be re-scored from the same data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from enum import Enum

import pandas as pd

from src.config import Thresholds
from src.contracts import CONTRACTS
from src.validator import ValidationReport


class Label(str, Enum):
    """The label a contract gets from the gates."""

    BULLISH_UNWIND = "BULLISH UNWIND"
    BEARISH_UNWIND = "BEARISH UNWIND"
    EXTREME_LONG = "EXTREME LONG"
    EXTREME_SHORT = "EXTREME SHORT"
    BULLISH_TREND = "BULLISH TREND"
    BEARISH_TREND = "BEARISH TREND"
    NEUTRAL = "NEUTRAL"

    @property
    def gate(self) -> int:
        return _GATE[self]

    @property
    def is_bullish(self) -> bool:
        """Active bullish: unwind or trend (D-004)."""
        return self in (Label.BULLISH_UNWIND, Label.BULLISH_TREND)

    @property
    def is_bearish(self) -> bool:
        """Active bearish: unwind or trend (D-004)."""
        return self in (Label.BEARISH_UNWIND, Label.BEARISH_TREND)


_GATE = {
    Label.BULLISH_UNWIND: 1,
    Label.BEARISH_UNWIND: 1,
    Label.EXTREME_LONG: 2,
    Label.EXTREME_SHORT: 2,
    Label.BULLISH_TREND: 3,
    Label.BEARISH_TREND: 3,
    Label.NEUTRAL: 4,
}


@dataclass(frozen=True)
class Classification:
    """The outcome of the gates for one contract-week."""

    label: Label
    comm_divergence: bool = False  # Gate 2 flag: commercials at the opposite extreme
    sign_mismatch: bool = False  # Gate 2: label and sign of Spec_Net disagree (D-002)


@dataclass(frozen=True)
class ContractSignal:
    """One contract's result for one report date. ``label`` is None when not scored."""

    symbol: str
    code: str
    report_date: date
    label: Label | None
    spec_net: int | None = None
    comm_net: int | None = None
    wow_flow: int | None = None
    spec_index: float | None = None
    comm_index: float | None = None
    prior_spec_index: float | None = None
    comm_divergence: bool = False
    sign_mismatch: bool = False
    notes: tuple[str, ...] = ()

    @property
    def scored(self) -> bool:
        return self.label is not None

    @property
    def gate(self) -> int | None:
        return self.label.gate if self.label else None


def _known(value: float | int | None) -> bool:
    return value is not None and not (isinstance(value, float) and math.isnan(value))


def classify(
    *,
    spec_net: float | None,
    wow_flow: float | None,
    spec_index: float | None,
    comm_index: float | None,
    prior_spec_index: float | None,
    thresholds: Thresholds,
) -> Classification:
    """Run the four gates in order; the first match wins.

    An undefined input (for example a flat window) never matches a gate, so the
    contract falls through to NEUTRAL.
    """
    t = thresholds
    if not (_known(spec_net) and _known(wow_flow) and _known(spec_index)):
        return Classification(Label.NEUTRAL)
    assert spec_net is not None and wow_flow is not None and spec_index is not None
    prior_known = _known(prior_spec_index)
    comm_known = _known(comm_index)

    # Gate 1: fresh unwind / squeeze
    if (
        spec_net < 0
        and wow_flow > 0
        and (
            spec_index <= t.unwind_low
            or (prior_known and prior_spec_index <= t.unwind_low_prior)  # type: ignore[operator]
        )
    ):
        return Classification(Label.BULLISH_UNWIND)
    if (
        spec_net > 0
        and wow_flow < 0
        and (
            spec_index >= t.unwind_high
            or (prior_known and prior_spec_index >= t.unwind_high_prior)  # type: ignore[operator]
        )
    ):
        return Classification(Label.BEARISH_UNWIND)

    # Gate 2: crowded exhaustion
    if spec_index >= t.extreme_high and wow_flow >= 0:
        return Classification(
            Label.EXTREME_LONG,
            comm_divergence=comm_known and comm_index <= t.comm_flag_low,  # type: ignore[operator]
            sign_mismatch=spec_net < 0,
        )
    if spec_index <= t.extreme_low and wow_flow <= 0:
        return Classification(
            Label.EXTREME_SHORT,
            comm_divergence=comm_known and comm_index >= t.comm_flag_high,  # type: ignore[operator]
            sign_mismatch=spec_net > 0,
        )

    # Gate 3: trend continuation (flow and net must both be strictly the same sign)
    if t.trend_min <= spec_index <= t.trend_max:
        if spec_net > 0 and wow_flow > 0:
            return Classification(Label.BULLISH_TREND)
        if spec_net < 0 and wow_flow < 0:
            return Classification(Label.BEARISH_TREND)

    # Gate 4: chop
    return Classification(Label.NEUTRAL)


def compute_metrics(frame: pd.DataFrame, window_weeks: int) -> pd.DataFrame:
    """Add nets, weekly flow and COT indices to every contract-week.

    Windows are counted in reports and include the current week (D-001). An
    index is NaN when its window is incomplete or flat (high equals low); the
    ``*_flat`` columns tell the two cases apart.
    """
    df = frame.sort_values(["code", "report_date"], kind="stable").reset_index(drop=True)
    df["spec_net"] = df["noncomm_long"] - df["noncomm_short"]
    df["comm_net"] = df["comm_long"] - df["comm_short"]
    by_code = df.groupby("code", sort=False)
    df["wow_flow"] = by_code["spec_net"].diff()
    df["reports"] = by_code.cumcount() + 1

    for prefix in ("spec", "comm"):
        net = df[f"{prefix}_net"].astype("float64")
        grouped = net.groupby(df["code"], sort=False)
        low = grouped.transform(lambda s: s.rolling(window_weeks, min_periods=window_weeks).min())
        high = grouped.transform(lambda s: s.rolling(window_weeks, min_periods=window_weeks).max())
        span = high - low
        df[f"{prefix}_flat"] = span == 0
        df[f"{prefix}_index"] = (net - low) / span.where(span != 0) * 100

    by_code = df.groupby("code", sort=False)
    df["prior_spec_index"] = by_code["spec_index"].shift(1)
    df["prior_spec_flat"] = by_code["spec_flat"].shift(1, fill_value=False)
    return df


def _int(value: object) -> int | None:
    return None if pd.isna(value) else int(value)  # type: ignore[arg-type]


def _float(value: object) -> float | None:
    return None if pd.isna(value) else float(value)  # type: ignore[arg-type]


def score_week(
    frame: pd.DataFrame,
    thresholds: Thresholds,
    *,
    report_date: date | None = None,
    validation: ValidationReport | None = None,
) -> list[ContractSignal]:
    """Score every contract for one report date (the latest by default).

    A contract the validator blocked, or one without enough history, gets no
    label and a note saying why. Results follow the order of ``CONTRACTS``.

    Raises:
        ValueError: there is no data, or no report with the requested date.
    """
    if frame.empty:
        raise ValueError("No positions to score.")
    metrics = compute_metrics(frame, thresholds.window_weeks)
    target = pd.Timestamp(report_date) if report_date else metrics["report_date"].max()
    if not (metrics["report_date"] == target).any():
        raise ValueError(f"No reports dated {target.date().isoformat()}.")

    blocked = validation.blocked_symbols if validation else frozenset()
    errors = {
        symbol: tuple(i.message for i in validation.errors if i.symbol == symbol)
        for symbol in blocked
    } if validation else {}
    rows = {row.code: row for row in metrics[metrics["report_date"] == target].itertuples(index=False)}
    present = set(metrics["code"])

    signals: list[ContractSignal] = []
    for contract in CONTRACTS:
        if contract.code not in present and contract.symbol not in blocked:
            continue
        identity = (contract.symbol, contract.code, target.date())
        if contract.symbol in blocked:
            signals.append(
                ContractSignal(*identity, label=None, notes=errors[contract.symbol])
            )
            continue
        row = rows.get(contract.code)
        if row is None:
            signals.append(
                ContractSignal(
                    *identity,
                    label=None,
                    notes=(f"No report dated {target.date().isoformat()} for this contract.",),
                )
            )
            continue
        signals.append(_signal_from_row(identity, row, thresholds))
    return signals


def _signal_from_row(
    identity: tuple[str, str, date], row: object, thresholds: Thresholds
) -> ContractSignal:
    window = thresholds.window_weeks
    facts = {
        "spec_net": _int(row.spec_net),  # type: ignore[attr-defined]
        "comm_net": _int(row.comm_net),  # type: ignore[attr-defined]
        "wow_flow": _int(row.wow_flow),  # type: ignore[attr-defined]
    }
    if row.reports < window:  # type: ignore[attr-defined]
        return ContractSignal(
            *identity,
            label=None,
            notes=(
                f"Only {row.reports} report(s) of history; {window} are needed.",  # type: ignore[attr-defined]
            ),
            **facts,
        )

    spec_index = _float(row.spec_index)  # type: ignore[attr-defined]
    comm_index = _float(row.comm_index)  # type: ignore[attr-defined]
    prior_index = _float(row.prior_spec_index)  # type: ignore[attr-defined]

    notes: list[str] = []
    if row.spec_flat:  # type: ignore[attr-defined]
        notes.append(
            f"Speculator COT Index is undefined (flat {window}-report range); "
            "labelled NEUTRAL (D-003)."
        )
    if row.comm_flat:  # type: ignore[attr-defined]
        notes.append(
            "Commercial COT Index is undefined (flat range); divergence flag not evaluated."
        )
    if row.prior_spec_flat:  # type: ignore[attr-defined]
        notes.append(
            "Prior-week Speculator index is undefined (flat range); "
            "the prior-week clause was not applied."
        )
    elif prior_index is None:
        notes.append(
            f"Prior-week index unavailable (needs {window + 1} reports); "
            "the prior-week clause was not applied."
        )

    result = classify(
        spec_net=facts["spec_net"],
        wow_flow=facts["wow_flow"],
        spec_index=spec_index,
        comm_index=comm_index,
        prior_spec_index=prior_index,
        thresholds=thresholds,
    )
    if result.sign_mismatch:
        side = "long" if (facts["spec_net"] or 0) > 0 else "short"
        notes.append(f"Label follows the index; speculators are net {side} (D-002).")

    return ContractSignal(
        *identity,
        label=result.label,
        spec_index=spec_index,
        comm_index=comm_index,
        prior_spec_index=prior_index,
        comm_divergence=result.comm_divergence,
        sign_mismatch=result.sign_mismatch,
        notes=tuple(notes),
        **facts,
    )
