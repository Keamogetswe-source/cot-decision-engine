"""Intermarket macro regime and the FX cross matrix (spec section 6, D-004).

Takes one report date's contract signals from the engine and answers two
questions: which macro regime is in force, and which currency pairs line up a
Bullish currency against a Bearish one. Pure computation, like the engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Mapping, Sequence

from src.contracts import CONTRACTS
from src.engine import ContractSignal, Label

Board = Mapping[str, ContractSignal]

SAFE_HAVENS = ("JPY", "CHF", "ZN")
RISK_OFF_INPUTS = ("XAU", "JPY", "CHF", "ZN", "ES")
GROWTH_INPUTS = ("WTI", "ES", "AUD", "CAD", "JPY", "CHF")
RULE_INPUTS = ("XAU", "JPY", "CHF", "ZN", "ES", "WTI", "AUD", "CAD")


class Regime(str, Enum):
    """The macro regime for a report date. MIXED means neither rule is met."""

    RISK_OFF = "RISK-OFF / INSURANCE BID"
    GROWTH = "GROWTH / REFLATION BID"
    MIXED = "MIXED"


@dataclass(frozen=True)
class CrossPair:
    """Long the Bullish currency, short the Bearish one."""

    long: str
    short: str
    long_label: Label
    short_label: Label


@dataclass(frozen=True)
class MacroReadout:
    """The week's regime, why it was called, the FX pairs, and any caveats."""

    report_date: date
    regime: Regime
    evidence: tuple[str, ...]
    cross_pairs: tuple[CrossPair, ...]
    caveats: tuple[str, ...]


def _label(board: Board, symbol: str) -> Label | None:
    signal = board.get(symbol)
    return signal.label if signal else None


def _bullish(board: Board, symbol: str) -> bool:
    label = _label(board, symbol)
    return label is not None and label.is_bullish


def _bearish(board: Board, symbol: str) -> bool:
    label = _label(board, symbol)
    return label is not None and label.is_bearish


def is_risk_off(board: Board) -> bool:
    """XAU Bullish, one of JPY/CHF/ZN Bullish, and ES Bearish or Exhausted Long."""
    return (
        _bullish(board, "XAU")
        and any(_bullish(board, symbol) for symbol in SAFE_HAVENS)
        and (_bearish(board, "ES") or _label(board, "ES") is Label.EXTREME_LONG)
    )


def is_growth(board: Board) -> bool:
    """WTI, ES, AUD and CAD Bullish while JPY and CHF are Bearish."""
    return (
        all(_bullish(board, symbol) for symbol in ("WTI", "ES", "AUD", "CAD"))
        and all(_bearish(board, symbol) for symbol in ("JPY", "CHF"))
    )


def cross_matrix(board: Board) -> tuple[CrossPair, ...]:
    """Every Bullish currency against every Bearish currency; currencies only.

    Pairs follow the order of ``CONTRACTS`` (Bullish side first), unranked.
    """
    bullish = [
        (c.symbol, _label(board, c.symbol))
        for c in CONTRACTS
        if c.is_currency and _bullish(board, c.symbol)
    ]
    bearish = [
        (c.symbol, _label(board, c.symbol))
        for c in CONTRACTS
        if c.is_currency and _bearish(board, c.symbol)
    ]
    return tuple(
        CrossPair(long, short, long_label, short_label)  # type: ignore[arg-type]
        for long, long_label in bullish
        for short, short_label in bearish
    )


def _describe(board: Board, symbols: Sequence[str]) -> list[str]:
    return [f"{symbol}: {_label(board, symbol).value}" for symbol in symbols]  # type: ignore[union-attr]


def read_macro(signals: Sequence[ContractSignal]) -> MacroReadout:
    """Build the macro readout from one report date's signals.

    A contract with no label (blocked, short history, or absent) counts as not
    met in every rule, and is listed in the caveats.

    Raises:
        ValueError: no signals, or signals from different report dates.
    """
    if not signals:
        raise ValueError("No signals to read.")
    dates = {signal.report_date for signal in signals}
    if len(dates) > 1:
        raise ValueError("Signals come from different report dates.")
    board = {signal.symbol: signal for signal in signals}

    evidence: list[str] = []
    caveats: list[str] = []
    if is_risk_off(board):
        regime = Regime.RISK_OFF
        havens = [s for s in SAFE_HAVENS if _bullish(board, s)]
        evidence = _describe(board, ["XAU", *havens, "ES"])
        if havens == ["ZN"]:
            caveats.append(
                "Risk-off rests on ZN alone. ZN is read from the Legacy non-commercial "
                "net, which mixes leveraged funds and asset managers (D-014)."
            )
    elif is_growth(board):
        regime = Regime.GROWTH
        evidence = _describe(board, GROWTH_INPUTS)
    else:
        regime = Regime.MIXED

    unlabelled = [symbol for symbol in RULE_INPUTS if _label(board, symbol) is None]
    if unlabelled:
        caveats.append(
            f"No label for {', '.join(unlabelled)}; the regime rules treat these as not met."
        )

    return MacroReadout(
        report_date=next(iter(dates)),
        regime=regime,
        evidence=tuple(evidence),
        cross_pairs=cross_matrix(board),
        caveats=tuple(caveats),
    )
