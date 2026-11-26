"""Tests for the macro regime readout and the FX cross matrix."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pandas as pd
import pytest

from src.config import Thresholds
from src.contracts import BY_CODE, BY_SYMBOL, CONTRACTS
from src.engine import ContractSignal, Label, score_week
from src.fetcher import COLUMNS, FIELD_MAP
from src.macro import Regime, cross_matrix, is_growth, is_risk_off, read_macro

DAY = date(2026, 11, 10)
BT, BU = Label.BULLISH_TREND, Label.BULLISH_UNWIND
RT, RU = Label.BEARISH_TREND, Label.BEARISH_UNWIND

RISK_OFF = {"XAU": BT, "JPY": BU, "ES": RT}
GROWTH = {"WTI": BT, "ES": BT, "AUD": BU, "CAD": BT, "JPY": RT, "CHF": RU}


def signal(symbol: str, label: Label | None) -> ContractSignal:
    return ContractSignal(
        symbol=symbol, code=BY_SYMBOL[symbol].code, report_date=DAY, label=label
    )


def board(**labels: Label | None) -> list[ContractSignal]:
    """All twelve contracts, NEUTRAL unless given; pass None for 'no label'."""
    return [signal(c.symbol, labels.get(c.symbol, Label.NEUTRAL)) for c in CONTRACTS]


def mapping(signals: list[ContractSignal]) -> dict[str, ContractSignal]:
    return {s.symbol: s for s in signals}


# ------------------------------------------------------------------ Risk-Off
def test_risk_off_basic() -> None:
    readout = read_macro(board(**RISK_OFF))
    assert readout.regime is Regime.RISK_OFF
    assert readout.evidence == (
        "XAU: BULLISH TREND",
        "JPY: BULLISH UNWIND",
        "ES: BEARISH TREND",
    )


@pytest.mark.parametrize("haven", ["JPY", "CHF", "ZN"])
def test_any_one_safe_haven_is_enough(haven: str) -> None:
    labels = {"XAU": BT, haven: BT, "ES": RT}
    assert read_macro(board(**labels)).regime is Regime.RISK_OFF


def test_exhausted_long_equities_count() -> None:
    labels = {**RISK_OFF, "ES": Label.EXTREME_LONG}
    assert read_macro(board(**labels)).regime is Regime.RISK_OFF


@pytest.mark.parametrize("gold", [BT, BU])
@pytest.mark.parametrize("equities", [RT, RU])
def test_unwind_and_trend_labels_both_count(gold: Label, equities: Label) -> None:
    labels = {"XAU": gold, "CHF": BT, "ES": equities}
    assert read_macro(board(**labels)).regime is Regime.RISK_OFF


@pytest.mark.parametrize(
    "overrides",
    [
        {"XAU": Label.NEUTRAL},
        {"XAU": Label.EXTREME_LONG},  # crowded, not an active bullish call
        {"XAU": RT},
        {"JPY": Label.NEUTRAL},  # no safe haven left
        {"ES": Label.NEUTRAL},
        {"ES": BT},
        {"ES": Label.EXTREME_SHORT},  # exhausted short is not Bearish or Exhausted Long
    ],
)
def test_risk_off_fails_when_a_condition_is_missing(overrides: dict) -> None:
    labels = {**RISK_OFF, **overrides}
    assert read_macro(board(**labels)).regime is Regime.MIXED


def test_zn_alone_carries_a_caveat() -> None:
    labels = {"XAU": BT, "ZN": BT, "ES": RT}
    readout = read_macro(board(**labels))
    assert readout.regime is Regime.RISK_OFF
    assert any("ZN alone" in c and "D-014" in c for c in readout.caveats)


def test_no_zn_caveat_when_another_safe_haven_agrees() -> None:
    labels = {"XAU": BT, "ZN": BT, "CHF": BT, "ES": RT}
    readout = read_macro(board(**labels))
    assert readout.regime is Regime.RISK_OFF
    assert not any("ZN alone" in c for c in readout.caveats)
    assert "ZN: BULLISH TREND" in readout.evidence


# -------------------------------------------------------------------- Growth
def test_growth_basic() -> None:
    readout = read_macro(board(**GROWTH))
    assert readout.regime is Regime.GROWTH
    assert len(readout.evidence) == 6


@pytest.mark.parametrize("symbol", ["WTI", "ES", "AUD", "CAD", "JPY", "CHF"])
def test_growth_needs_every_condition(symbol: str) -> None:
    labels = {**GROWTH, symbol: Label.NEUTRAL}
    assert read_macro(board(**labels)).regime is Regime.MIXED


def test_growth_needs_both_aud_and_cad() -> None:
    labels = {**GROWTH, "CAD": Label.NEUTRAL}
    assert not is_growth(mapping(board(**labels)))


# ------------------------------------------------------------- no label / mixed
def test_nothing_triggered_is_mixed() -> None:
    readout = read_macro(board())
    assert readout.regime is Regime.MIXED
    assert readout.evidence == ()
    assert readout.cross_pairs == ()


def test_a_contract_without_a_label_counts_as_not_met_and_is_listed() -> None:
    readout = read_macro(board(**{**RISK_OFF, "XAU": None}))
    assert readout.regime is Regime.MIXED
    assert any("XAU" in c and "not met" in c for c in readout.caveats)


def test_absent_contracts_are_listed_too() -> None:
    signals = [s for s in board(**RISK_OFF) if s.symbol != "WTI"]
    readout = read_macro(signals)
    assert readout.regime is Regime.RISK_OFF
    assert any("WTI" in c for c in readout.caveats)


def test_the_two_regimes_can_never_both_hold() -> None:
    rng = random.Random(7)
    choices = [None, *Label]
    for _ in range(3000):
        b = mapping(board(**{c.symbol: rng.choice(choices) for c in CONTRACTS}))
        assert not (is_risk_off(b) and is_growth(b))


def test_readout_carries_the_report_date() -> None:
    assert read_macro(board()).report_date == DAY


def test_no_signals_raises() -> None:
    with pytest.raises(ValueError, match="No signals"):
        read_macro([])


def test_mixed_report_dates_raise() -> None:
    signals = board()
    signals[0] = ContractSignal(
        symbol="JPY", code=BY_SYMBOL["JPY"].code, report_date=DAY - timedelta(days=7), label=BT
    )
    with pytest.raises(ValueError, match="different report dates"):
        read_macro(signals)


# --------------------------------------------------------------- cross matrix
def test_every_bullish_currency_pairs_with_every_bearish_one_in_order() -> None:
    labels = {"EUR": BT, "AUD": BU, "JPY": RT, "GBP": RU}
    pairs = cross_matrix(mapping(board(**labels)))
    assert [(p.long, p.short) for p in pairs] == [
        ("EUR", "JPY"),
        ("EUR", "GBP"),
        ("AUD", "JPY"),
        ("AUD", "GBP"),
    ]
    assert pairs[0].long_label is BT and pairs[0].short_label is RT


def test_commodities_equities_and_bonds_are_never_paired() -> None:
    labels = {"XAU": BT, "WTI": BT, "ES": RT, "ZN": RT, "EUR": BT}
    assert cross_matrix(mapping(board(**labels))) == ()
    labels = {"XAU": BT, "ZN": BT, "ES": RT, "WTI": RT, "EUR": BT, "JPY": RT}
    symbols = {s for p in cross_matrix(mapping(board(**labels))) for s in (p.long, p.short)}
    assert symbols == {"EUR", "JPY"}


def test_only_active_labels_make_pairs() -> None:
    labels = {"EUR": Label.EXTREME_LONG, "AUD": BT, "JPY": Label.NEUTRAL, "GBP": Label.EXTREME_SHORT}
    assert cross_matrix(mapping(board(**labels))) == ()


def test_the_dollar_index_counts_as_a_currency() -> None:
    pairs = cross_matrix(mapping(board(EUR=BT, USD=RT)))
    assert [(p.long, p.short) for p in pairs] == [("EUR", "USD")]


def test_unlabelled_currencies_are_left_out() -> None:
    labels = {"EUR": BT, "JPY": None, "GBP": RT}
    pairs = cross_matrix(mapping(board(**labels)))
    assert [(p.long, p.short) for p in pairs] == [("EUR", "GBP")]


def test_no_pairs_without_both_sides() -> None:
    assert cross_matrix(mapping(board(EUR=BT, AUD=BT))) == ()
    assert cross_matrix(mapping(board(JPY=RT, GBP=RT))) == ()


# ------------------------------------------------------------------ end to end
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


def frame_from_nets(spec_nets: list[int], code: str) -> pd.DataFrame:
    rows = []
    for i, spec in enumerate(spec_nets):
        rows.append(
            {
                "report_date": pd.Timestamp(date(2026, 1, 6) + timedelta(weeks=i)),
                "code": code,
                "symbol": BY_CODE[code].symbol,
                "noncomm_long": 1000 + spec,
                "noncomm_short": 1000,
                "comm_long": 2000 + (i * 7) % 11,
                "comm_short": 2000,
                "open_interest": 5000,
            }
        )
    frame = pd.DataFrame(rows, columns=COLUMNS)
    for column in FIELD_MAP.values():
        frame[column] = frame[column].astype("Int64")
    return frame


def test_engine_signals_feed_the_readout() -> None:
    bull = [0 if i % 2 == 0 else 100 for i in range(28)] + [50, 60]  # BULLISH TREND
    bear = [0 if i % 2 == 0 else -100 for i in range(28)] + [-50, -60]  # BEARISH TREND
    frame = pd.concat(
        [
            frame_from_nets(bull, BY_SYMBOL["XAU"].code),
            frame_from_nets(bull, BY_SYMBOL["JPY"].code),
            frame_from_nets(bear, BY_SYMBOL["ES"].code),
        ],
        ignore_index=True,
    )
    readout = read_macro(score_week(frame, T))
    assert readout.regime is Regime.RISK_OFF
    assert readout.report_date == date(2026, 1, 6) + timedelta(weeks=29)
    assert [(p.long, p.short) for p in readout.cross_pairs] == []  # only one currency is active
