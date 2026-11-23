"""Tests for the data validator. Frames are built in memory; no network."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from src.contracts import BY_SYMBOL, all_codes
from src.fetcher import COLUMNS, FIELD_MAP
from src.validator import (
    Severity,
    ValidationReport,
    validate_positions,
)

XAU = BY_SYMBOL["XAU"].code
START = date(2026, 1, 6)  # a Tuesday
TODAY = date(2026, 7, 31)  # three days after the 30th report below
WEEKS = 30


def make_frame(weeks: int = WEEKS, codes: list[str] | None = None) -> pd.DataFrame:
    """Clean weekly data for each contract, with nets that vary week to week."""
    from src.contracts import BY_CODE

    rows = []
    for code in codes or all_codes():
        for i in range(weeks):
            rows.append(
                {
                    "report_date": pd.Timestamp(START + timedelta(weeks=i)),
                    "code": code,
                    "symbol": BY_CODE[code].symbol,
                    "noncomm_long": 1000 + 13 * i,
                    "noncomm_short": 500 + 5 * (i % 7),
                    "comm_long": 800 + 3 * i,
                    "comm_short": 900 + 7 * (i % 5),
                    "open_interest": 5000 + i,
                }
            )
    frame = pd.DataFrame(rows, columns=COLUMNS)
    for column in FIELD_MAP.values():
        frame[column] = frame[column].astype("Int64")
    return frame


def check(frame: pd.DataFrame, **kwargs) -> ValidationReport:
    return validate_positions(frame, today=TODAY, **kwargs)


def codes_of(report: ValidationReport, symbol: str | None = None) -> set[str]:
    return {i.code for i in report.issues if symbol is None or i.symbol == symbol}


def row_index(frame: pd.DataFrame, code: str, week: int) -> int:
    date_ = pd.Timestamp(START + timedelta(weeks=week))
    matches = frame.index[(frame["code"] == code) & (frame["report_date"] == date_)]
    return int(matches[0])


def test_clean_data_has_no_issues() -> None:
    report = check(make_frame())
    assert report.ok
    assert report.issues == ()
    assert report.blocked_symbols == frozenset()


def test_empty_frame_is_an_error() -> None:
    report = check(make_frame().iloc[0:0])
    assert not report.ok
    assert codes_of(report) == {"empty"}


def test_missing_contract_is_an_error() -> None:
    frame = make_frame()
    frame = frame[frame["code"] != XAU]
    report = check(frame)
    assert "missing_contract" in codes_of(report, "XAU")
    assert report.blocked_symbols == {"XAU"}


def test_duplicate_week_is_an_error() -> None:
    frame = make_frame()
    frame = pd.concat([frame, frame[frame["code"] == XAU].iloc[[5]]], ignore_index=True)
    report = check(frame)
    assert "duplicate_week" in codes_of(report, "XAU")
    assert report.blocked_symbols == {"XAU"}


def test_missing_value_inside_the_window_is_an_error() -> None:
    frame = make_frame()
    frame.loc[row_index(frame, XAU, 29), "comm_long"] = pd.NA
    report = check(frame)
    assert "null_values" in codes_of(report, "XAU")
    assert report.blocked_symbols == {"XAU"}


def test_missing_value_before_the_window_is_only_a_warning() -> None:
    frame = make_frame()
    frame.loc[row_index(frame, XAU, 0), "comm_long"] = pd.NA
    report = check(frame)
    issue = next(i for i in report.issues if i.code == "null_values")
    assert issue.severity is Severity.WARNING
    assert report.ok


def test_negative_positions_are_an_error() -> None:
    frame = make_frame()
    frame.loc[row_index(frame, XAU, 10), "noncomm_short"] = -4
    report = check(frame)
    assert "negative_values" in codes_of(report, "XAU")
    assert not report.ok


def test_missing_week_inside_the_window_is_an_error() -> None:
    frame = make_frame()
    frame = frame.drop(row_index(frame, XAU, 20))
    report = check(frame)
    issue = next(i for i in report.issues if i.code == "missing_weeks")
    assert issue.severity is Severity.ERROR
    assert "1 week(s) missing" in issue.message
    assert report.blocked_symbols == {"XAU"}


def test_missing_week_before_the_window_is_only_a_warning() -> None:
    frame = make_frame()
    frame = frame.drop(row_index(frame, XAU, 1))
    report = check(frame)
    issue = next(i for i in report.issues if i.code == "missing_weeks")
    assert issue.severity is Severity.WARNING
    assert report.ok


def test_two_missing_weeks_are_counted() -> None:
    frame = make_frame()
    frame = frame.drop([row_index(frame, XAU, 20), row_index(frame, XAU, 21)])
    report = check(frame)
    issue = next(i for i in report.issues if i.code == "missing_weeks")
    assert "2 week(s) missing" in issue.message


def test_holiday_shifted_date_is_only_a_note() -> None:
    frame = make_frame()
    index = row_index(frame, XAU, 10)
    frame.loc[index, "report_date"] = frame.loc[index, "report_date"] + timedelta(days=1)
    report = check(frame)
    assert codes_of(report) == {"holiday_shift"}
    assert report.infos and report.ok


def test_reports_too_close_together_are_a_warning() -> None:
    frame = make_frame()
    extra = frame[frame["code"] == XAU].iloc[[10]].copy()
    extra["report_date"] = extra["report_date"] + timedelta(days=3)
    report = check(pd.concat([frame, extra], ignore_index=True))
    assert "irregular_spacing" in codes_of(report, "XAU")


def test_short_history_is_an_error_for_every_contract() -> None:
    report = check(make_frame(weeks=20))
    assert "short_history" in codes_of(report)
    assert len(report.blocked_symbols) == len(all_codes())


def test_a_contract_behind_the_others_is_an_error() -> None:
    frame = make_frame()
    frame = frame.drop(row_index(frame, XAU, WEEKS - 1))
    report = check(frame)
    assert "date_mismatch" in codes_of(report, "XAU")
    assert report.blocked_symbols == {"XAU"}


def test_stale_data_is_a_warning() -> None:
    report = validate_positions(make_frame(), today=date(2026, 8, 20))
    issue = next(i for i in report.issues if i.code == "stale_data")
    assert issue.severity is Severity.WARNING
    assert issue.symbol is None
    assert report.ok


def test_flat_speculator_net_is_a_zero_range_warning() -> None:
    frame = make_frame()
    mask = frame["code"] == XAU
    frame.loc[mask, "noncomm_long"] = 1000
    frame.loc[mask, "noncomm_short"] = 500
    report = check(frame)
    issue = next(i for i in report.issues if i.code == "zero_range")
    assert issue.severity is Severity.WARNING
    assert "Speculator" in issue.message
    assert report.zero_range_symbols == {"XAU"}
    assert report.ok  # warned, not blocked: the engine labels it NEUTRAL


def test_flat_commercial_net_is_a_zero_range_warning() -> None:
    frame = make_frame()
    mask = frame["code"] == XAU
    frame.loc[mask, "comm_long"] = 800
    frame.loc[mask, "comm_short"] = 900
    report = check(frame)
    messages = [i.message for i in report.issues if i.code == "zero_range"]
    assert len(messages) == 1 and "Commercial" in messages[0]


def test_zero_range_in_the_prior_window_only() -> None:
    frame = make_frame()
    mask = (frame["code"] == XAU) & (frame["report_date"] < pd.Timestamp(START + timedelta(weeks=WEEKS - 1)))
    frame.loc[mask, "noncomm_long"] = 1000
    frame.loc[mask, "noncomm_short"] = 500
    report = check(frame)
    issue = next(i for i in report.issues if i.code == "zero_range")
    assert "prior-week" in issue.message and "current" not in issue.message


def test_bad_report_date_is_an_error() -> None:
    frame = make_frame()
    frame.loc[row_index(frame, XAU, 5), "report_date"] = pd.NaT
    report = check(frame)
    assert "bad_date" in codes_of(report, "XAU")


def test_missing_columns_are_an_error() -> None:
    report = check(make_frame().drop(columns=["comm_long"]))
    assert codes_of(report) == {"bad_columns"}


def test_codes_argument_limits_the_check() -> None:
    frame = make_frame(codes=[XAU])
    assert check(frame, codes=[XAU]).issues == ()
    assert "missing_contract" in codes_of(check(frame))


def test_issues_are_sorted_most_serious_first() -> None:
    frame = make_frame()
    frame.loc[row_index(frame, XAU, 0), "comm_long"] = pd.NA  # warning
    frame.loc[row_index(frame, XAU, 10), "noncomm_short"] = -4  # error
    report = check(frame)
    severities = [i.severity for i in report.issues]
    assert severities == sorted(severities, key=lambda s: ["error", "warning", "info"].index(s.value))


def test_for_symbol_filters_issues() -> None:
    frame = make_frame()
    frame.loc[row_index(frame, XAU, 10), "noncomm_short"] = -4
    report = check(frame)
    assert report.for_symbol("XAU") and not report.for_symbol("ES")


def test_markdown_summary() -> None:
    assert check(make_frame()).to_markdown() == "**Data quality:** no issues found."
    frame = make_frame()
    frame.loc[row_index(frame, XAU, 10), "noncomm_short"] = -4
    text = check(frame).to_markdown()
    assert "1 error(s)" in text and "| error | XAU | negative_values |" in text


@pytest.mark.parametrize("window", [10, 26])
def test_window_argument_changes_the_history_needed(window: int) -> None:
    report = check(make_frame(weeks=12), window_weeks=window)
    assert ("short_history" in codes_of(report)) == (window == 26)
