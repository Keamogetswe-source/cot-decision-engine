"""Tests for the metrics and the four gates. Frames are built in memory."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from src.config import Thresholds
from src.contracts import BY_CODE, BY_SYMBOL
from src.engine import Label, classify, compute_metrics, score_week
from src.fetcher import COLUMNS, FIELD_MAP
from src.validator import Issue, Severity, ValidationReport

XAU = BY_SYMBOL["XAU"].code
ES = BY_SYMBOL["ES"].code
JPY = BY_SYMBOL["JPY"].code
START = date(2026, 1, 6)

# Fixed on purpose: these tests must not depend on any config file.
T = Thresholds(
    window_weeks=26,
    unwind_low=30,
    unwind_low_prior=20,
    unwind_high=70,
    unwind_high_prior=80,
    extreme_high=95,
    extreme_low=5,
    comm_flag_low=20,
    comm_flag_high=80,
    trend_min=25,
    trend_max=75,
)


def frame_from_nets(
    spec_nets: list[int],
    comm_nets: list[int] | None = None,
    code: str = XAU,
) -> pd.DataFrame:
    """One contract whose speculator and commercial nets are exactly as given."""
    comm_nets = comm_nets or [(i * 7) % 11 for i in range(len(spec_nets))]
    rows = []
    for i, (spec, comm) in enumerate(zip(spec_nets, comm_nets)):
        rows.append(
            {
                "report_date": pd.Timestamp(START + timedelta(weeks=i)),
                "code": code,
                "symbol": BY_CODE[code].symbol,
                "noncomm_long": 1000 + spec,
                "noncomm_short": 1000,
                "comm_long": 2000 + comm,
                "comm_short": 2000,
                "open_interest": 5000,
            }
        )
    frame = pd.DataFrame(rows, columns=COLUMNS)
    for column in FIELD_MAP.values():
        frame[column] = frame[column].astype("Int64")
    return frame


def latest(frame: pd.DataFrame, **kwargs):
    signals = score_week(frame, T, **kwargs)
    assert len(signals) == 1
    return signals[0]


def run(spec_net=-100, wow=10, idx=50.0, comm=50.0, prior=None):
    return classify(
        spec_net=spec_net,
        wow_flow=wow,
        spec_index=idx,
        comm_index=comm,
        prior_spec_index=prior,
        thresholds=T,
    )


# ------------------------------------------------------------------ Gate 1
def test_bullish_unwind_at_the_threshold() -> None:
    assert run(spec_net=-100, wow=10, idx=T.unwind_low).label is Label.BULLISH_UNWIND


def test_bullish_unwind_through_the_prior_week_clause() -> None:
    result = run(spec_net=-100, wow=10, idx=50, prior=T.unwind_low_prior)
    assert result.label is Label.BULLISH_UNWIND


def test_bullish_unwind_needs_positive_flow() -> None:
    assert run(spec_net=-100, wow=0, idx=T.unwind_low).label is Label.NEUTRAL


def test_bullish_unwind_needs_a_net_short() -> None:
    assert run(spec_net=10, wow=5, idx=10).label is Label.NEUTRAL


def test_bearish_unwind_at_the_threshold() -> None:
    assert run(spec_net=100, wow=-10, idx=T.unwind_high).label is Label.BEARISH_UNWIND


def test_bearish_unwind_through_the_prior_week_clause() -> None:
    result = run(spec_net=100, wow=-10, idx=60, prior=T.unwind_high_prior)
    assert result.label is Label.BEARISH_UNWIND


def test_unwind_beats_the_extreme_gate() -> None:
    assert run(spec_net=100, wow=-10, idx=99).label is Label.BEARISH_UNWIND
    assert run(spec_net=-100, wow=10, idx=1).label is Label.BULLISH_UNWIND


def test_just_outside_the_unwind_threshold_is_not_an_unwind() -> None:
    assert run(spec_net=-100, wow=10, idx=T.unwind_low + 0.1).label is not Label.BULLISH_UNWIND
    assert run(spec_net=100, wow=-10, idx=T.unwind_high - 0.1).label is not Label.BEARISH_UNWIND


# ------------------------------------------------------------------ Gate 2
def test_extreme_long_at_the_threshold_with_zero_flow() -> None:
    assert run(spec_net=50, wow=0, idx=T.extreme_high).label is Label.EXTREME_LONG


def test_extreme_short_at_the_threshold_with_zero_flow() -> None:
    assert run(spec_net=-50, wow=0, idx=T.extreme_low).label is Label.EXTREME_SHORT


def test_extreme_long_commercial_flag() -> None:
    flagged = run(spec_net=50, wow=0, idx=99, comm=T.comm_flag_low)
    assert flagged.comm_divergence
    assert not run(spec_net=50, wow=0, idx=99, comm=T.comm_flag_low + 0.1).comm_divergence


def test_extreme_short_commercial_flag() -> None:
    flagged = run(spec_net=-50, wow=0, idx=1, comm=T.comm_flag_high)
    assert flagged.comm_divergence
    assert not run(spec_net=-50, wow=0, idx=1, comm=T.comm_flag_high - 0.1).comm_divergence


def test_extreme_flag_needs_a_known_commercial_index() -> None:
    assert not run(spec_net=50, wow=0, idx=99, comm=float("nan")).comm_divergence


def test_sign_mismatch_on_extreme_short_with_net_long_speculators() -> None:
    result = run(spec_net=5, wow=-1, idx=1)
    assert result.label is Label.EXTREME_SHORT and result.sign_mismatch


def test_sign_mismatch_on_extreme_long_with_net_short_speculators() -> None:
    result = run(spec_net=-5, wow=1, idx=99)
    assert result.label is Label.EXTREME_LONG and result.sign_mismatch


def test_no_sign_mismatch_when_they_agree() -> None:
    assert not run(spec_net=5, wow=1, idx=99).sign_mismatch


# ------------------------------------------------------------------ Gate 3
def test_bullish_trend() -> None:
    assert run(spec_net=10, wow=1, idx=50).label is Label.BULLISH_TREND


def test_bearish_trend() -> None:
    assert run(spec_net=-10, wow=-1, idx=50).label is Label.BEARISH_TREND


def test_trend_range_is_inclusive() -> None:
    assert run(spec_net=10, wow=1, idx=T.trend_min).label is Label.BULLISH_TREND
    assert run(spec_net=10, wow=1, idx=T.trend_max).label is Label.BULLISH_TREND


def test_trend_range_just_outside_is_neutral() -> None:
    assert run(spec_net=-10, wow=-1, idx=T.trend_min - 0.1).label is Label.NEUTRAL


def test_trend_needs_flow_and_net_to_agree() -> None:
    assert run(spec_net=10, wow=-1, idx=50).label is Label.NEUTRAL
    assert run(spec_net=-10, wow=1, idx=50).label is Label.NEUTRAL


def test_zero_net_or_zero_flow_is_never_a_trend() -> None:
    assert run(spec_net=0, wow=1, idx=50).label is Label.NEUTRAL
    assert run(spec_net=10, wow=0, idx=50).label is Label.NEUTRAL


# ------------------------------------------------------------------ Gate 4
def test_undefined_inputs_are_neutral() -> None:
    assert run(idx=float("nan")).label is Label.NEUTRAL
    assert run(wow=None).label is Label.NEUTRAL
    assert run(spec_net=None).label is Label.NEUTRAL


def test_undefined_prior_index_skips_only_the_prior_clause() -> None:
    assert run(spec_net=-100, wow=10, idx=50, prior=float("nan")).label is Label.NEUTRAL
    assert run(spec_net=-100, wow=10, idx=10, prior=float("nan")).label is Label.BULLISH_UNWIND


def test_label_helpers() -> None:
    assert Label.BULLISH_TREND.is_bullish and Label.BULLISH_UNWIND.is_bullish
    assert Label.BEARISH_TREND.is_bearish and Label.BEARISH_UNWIND.is_bearish
    assert not Label.EXTREME_LONG.is_bullish and not Label.NEUTRAL.is_bearish
    assert [Label.BULLISH_UNWIND.gate, Label.EXTREME_SHORT.gate, Label.BEARISH_TREND.gate, Label.NEUTRAL.gate] == [1, 2, 3, 4]


# ----------------------------------------------------------- metrics (index)
def test_index_uses_only_the_current_window() -> None:
    # 30 reports. The four 500s sit outside the 26-report window and must be ignored.
    nets = [500] * 4 + [100, 300] + [200] * 22 + [250, 150]
    signal = latest(frame_from_nets(nets))
    assert signal.spec_net == 150
    assert signal.wow_flow == -100
    assert signal.spec_index == pytest.approx(25.0)  # (150-100)/(300-100)


def test_prior_index_has_its_own_window() -> None:
    nets = [500] * 4 + [100, 300] + [200] * 22 + [250, 150]
    signal = latest(frame_from_nets(nets))
    # Prior window includes the first 500: (250-100)/(500-100)
    assert signal.prior_spec_index == pytest.approx(37.5)


def test_a_new_high_scores_100_because_the_window_includes_the_current_week() -> None:
    signal = latest(frame_from_nets(list(range(1, 31))))
    assert signal.spec_index == pytest.approx(100.0)


def test_a_new_low_scores_0() -> None:
    signal = latest(frame_from_nets(list(range(30, 0, -1))))
    assert signal.spec_index == pytest.approx(0.0)


def test_prior_index_equals_the_previous_weeks_own_score() -> None:
    frame = frame_from_nets([(i * 37) % 101 for i in range(35)])
    now = latest(frame)
    previous = latest(frame, report_date=now.report_date - timedelta(weeks=1))
    assert now.prior_spec_index == pytest.approx(previous.spec_index)


def test_scoring_a_past_week_ignores_later_data() -> None:
    nets = [(i * 37) % 101 for i in range(35)]
    full = latest(frame_from_nets(nets), report_date=START + timedelta(weeks=30))
    cut = latest(frame_from_nets(nets[:31]))
    assert full.spec_index == pytest.approx(cut.spec_index)


def test_compute_metrics_marks_flat_and_incomplete_windows() -> None:
    metrics = compute_metrics(frame_from_nets([100] * 30), 26)
    assert metrics["spec_index"].isna().all()
    assert metrics["spec_flat"].iloc[25:].all()
    assert not metrics["spec_flat"].iloc[:25].any()  # incomplete, not flat


# ---------------------------------------------------- scoring a whole week
def test_trend_end_to_end() -> None:
    bull = [0 if i % 2 == 0 else 100 for i in range(28)] + [50, 60]
    signal = latest(frame_from_nets(bull))
    assert signal.label is Label.BULLISH_TREND
    assert signal.spec_index == pytest.approx(60.0)
    assert signal.gate == 3

    bear = [0 if i % 2 == 0 else -100 for i in range(28)] + [-50, -60]
    assert latest(frame_from_nets(bear)).label is Label.BEARISH_TREND


def test_extreme_long_with_commercial_divergence_end_to_end() -> None:
    signal = latest(frame_from_nets(list(range(30)), list(range(30, 0, -1))))
    assert signal.label is Label.EXTREME_LONG
    assert signal.comm_divergence
    assert signal.comm_index == pytest.approx(0.0)


def test_sign_mismatch_note_end_to_end() -> None:
    # Net stays long but sits at the bottom of its own range and falls further.
    nets = [300] * 28 + [120, 100]
    signal = latest(frame_from_nets(nets))
    assert signal.label is Label.EXTREME_SHORT
    assert signal.sign_mismatch
    assert any("D-002" in note for note in signal.notes)


def test_flat_speculator_range_is_neutral_with_a_note() -> None:
    signal = latest(frame_from_nets([100] * 30))
    assert signal.label is Label.NEUTRAL
    assert signal.spec_index is None
    assert any("D-003" in note for note in signal.notes)


def test_flat_commercial_range_skips_the_flag_but_still_labels() -> None:
    frame = frame_from_nets(list(range(30)), [5] * 30)
    signal = latest(frame)
    assert signal.label is Label.EXTREME_LONG
    assert not signal.comm_divergence
    assert any("Commercial" in note for note in signal.notes)


def test_blocked_contract_gets_no_label() -> None:
    validation = ValidationReport(
        issues=(Issue(Severity.ERROR, "negative_values", "A position count is negative.", "XAU"),)
    )
    signal = latest(frame_from_nets(list(range(30))), validation=validation)
    assert signal.label is None and not signal.scored and signal.gate is None
    assert signal.notes == ("A position count is negative.",)


def test_early_week_without_enough_history_is_not_scored() -> None:
    signal = latest(frame_from_nets(list(range(30))), report_date=START + timedelta(weeks=10))
    assert signal.label is None
    assert "history" in signal.notes[0]
    assert signal.spec_net == 10


def test_prior_week_clause_note_when_history_is_exactly_the_window() -> None:
    signal = latest(frame_from_nets(list(range(26))))
    assert signal.prior_spec_index is None
    assert any("Prior-week index unavailable" in note for note in signal.notes)


def test_contracts_follow_the_contract_order() -> None:
    nets = list(range(30))
    frame = pd.concat(
        [frame_from_nets(nets, code=ES), frame_from_nets(nets, code=XAU), frame_from_nets(nets, code=JPY)],
        ignore_index=True,
    )
    assert [s.symbol for s in score_week(frame, T)] == ["JPY", "XAU", "ES"]


def test_a_contract_with_no_report_that_week_is_not_scored() -> None:
    nets = list(range(30))
    frame = pd.concat(
        [frame_from_nets(nets, code=XAU), frame_from_nets(nets[:29], code=ES)],
        ignore_index=True,
    )
    by_symbol = {s.symbol: s for s in score_week(frame, T)}
    assert by_symbol["XAU"].scored
    assert not by_symbol["ES"].scored and "No report dated" in by_symbol["ES"].notes[0]


def test_a_contract_missing_from_the_data_is_blocked_by_the_validator() -> None:
    validation = ValidationReport(
        issues=(Issue(Severity.ERROR, "missing_contract", "No rows for this contract.", "ES"),)
    )
    signals = {s.symbol: s for s in score_week(frame_from_nets(list(range(30))), T, validation=validation)}
    assert signals["ES"].label is None and signals["ES"].notes == ("No rows for this contract.",)


def test_unknown_report_date_raises() -> None:
    with pytest.raises(ValueError, match="No reports dated"):
        score_week(frame_from_nets(list(range(30))), T, report_date=date(2020, 1, 7))


def test_empty_frame_raises() -> None:
    with pytest.raises(ValueError, match="No positions"):
        score_week(frame_from_nets(list(range(30))).iloc[0:0], T)
