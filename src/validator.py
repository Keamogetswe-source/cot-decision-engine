"""Data-quality checks for weekly COT positions.

The validator only reports. It never repairs, drops or fills data, so every
problem stays visible in the report. Errors block a contract from being scored;
warnings and notes are for the report.

Windows are counted in reports, not calendar weeks: a missing week inside the
scoring window is an error, so a window never silently stretches across a gap.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Sequence

import pandas as pd

from src.contracts import BY_CODE, all_codes
from src.fetcher import COLUMNS, FIELD_MAP

DEFAULT_WINDOW_WEEKS = 26
MAX_AGE_DAYS = 12  # a report is at most ~10 days old just before the next Friday release
POSITION_COLUMNS: list[str] = list(FIELD_MAP.values())
TUESDAY = 1
NORMAL_GAP_MIN_DAYS = 6  # one week, allowing a one-day holiday shift either way
NORMAL_GAP_MAX_DAYS = 8


class Severity(str, Enum):
    """How serious an issue is."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


_ORDER = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}


@dataclass(frozen=True)
class Issue:
    """One finding. ``symbol`` is None when it applies to the whole data set."""

    severity: Severity
    code: str
    message: str
    symbol: str | None = None


@dataclass(frozen=True)
class ValidationReport:
    """All findings, sorted with the most serious first."""

    issues: tuple[Issue, ...] = ()

    @property
    def errors(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.severity is Severity.ERROR)

    @property
    def warnings(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.severity is Severity.WARNING)

    @property
    def infos(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.severity is Severity.INFO)

    @property
    def ok(self) -> bool:
        """True when nothing blocks scoring."""
        return not self.errors

    @property
    def blocked_symbols(self) -> frozenset[str]:
        """Contracts with at least one error; the engine should not score them."""
        return frozenset(i.symbol for i in self.errors if i.symbol)

    @property
    def zero_range_symbols(self) -> frozenset[str]:
        """Contracts whose index is undefined; the engine labels them NEUTRAL (D-003)."""
        return frozenset(
            i.symbol for i in self.issues if i.code == "zero_range" and i.symbol
        )

    def for_symbol(self, symbol: str) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.symbol == symbol)

    def to_markdown(self) -> str:
        """A short Markdown summary for the weekly report."""
        if not self.issues:
            return "**Data quality:** no issues found."
        lines = [
            f"**Data quality:** {len(self.errors)} error(s), "
            f"{len(self.warnings)} warning(s), {len(self.infos)} note(s)",
            "",
            "| Severity | Contract | Check | Detail |",
            "|---|---|---|---|",
        ]
        for issue in self.issues:
            detail = issue.message.replace("|", "/")
            lines.append(
                f"| {issue.severity.value} | {issue.symbol or 'all'} "
                f"| {issue.code} | {detail} |"
            )
        return "\n".join(lines)


def validate_positions(
    frame: pd.DataFrame,
    *,
    window_weeks: int = DEFAULT_WINDOW_WEEKS,
    codes: Sequence[str] | None = None,
    today: date | None = None,
    max_age_days: int = MAX_AGE_DAYS,
) -> ValidationReport:
    """Check weekly positions (the frame ``load_positions`` returns).

    A full signal needs ``window_weeks + 1`` usable reports: the current window
    plus the prior week's window (D-001).
    """
    expected = list(codes) if codes is not None else all_codes()
    if frame.empty:
        return _report([Issue(Severity.ERROR, "empty", "No positions were loaded.")])
    absent = [column for column in COLUMNS if column not in frame.columns]
    if absent:
        return _report(
            [Issue(Severity.ERROR, "bad_columns", f"Missing columns: {absent}.")]
        )

    scoped = frame[frame["code"].isin(expected)]
    overall_latest = scoped["report_date"].max()
    if pd.isna(overall_latest):
        return _report(
            [Issue(Severity.ERROR, "bad_date", "No row has a valid report date.")]
        )

    issues: list[Issue] = []
    for code in expected:
        symbol = BY_CODE[code].symbol if code in BY_CODE else code
        rows = scoped[scoped["code"] == code]
        if rows.empty:
            issues.append(
                Issue(Severity.ERROR, "missing_contract", "No rows for this contract.", symbol)
            )
            continue
        issues.extend(_check_contract(symbol, rows, overall_latest, window_weeks))

    age = ((today or date.today()) - overall_latest.date()).days
    if age > max_age_days:
        issues.append(
            Issue(
                Severity.WARNING,
                "stale_data",
                f"The latest report ({overall_latest.date().isoformat()}) is {age} days old; "
                f"expected at most {max_age_days}.",
            )
        )
    return _report(issues)


def _check_contract(
    symbol: str,
    rows: pd.DataFrame,
    overall_latest: pd.Timestamp,
    window_weeks: int,
) -> list[Issue]:
    issues: list[Issue] = []
    scoring_weeks = window_weeks + 1
    rows = rows.sort_values("report_date", kind="stable").reset_index(drop=True)

    bad_dates = rows["report_date"].isna()
    if bad_dates.any():
        issues.append(
            Issue(
                Severity.ERROR,
                "bad_date",
                f"{int(bad_dates.sum())} row(s) have no valid report date.",
                symbol,
            )
        )
        rows = rows[~bad_dates].reset_index(drop=True)
    if rows.empty:
        return issues

    duplicated = rows["report_date"].duplicated(keep=False)
    if duplicated.any():
        dates = sorted({d.date().isoformat() for d in rows.loc[duplicated, "report_date"]})
        issues.append(
            Issue(
                Severity.ERROR,
                "duplicate_week",
                f"More than one row for {', '.join(dates[:3])}"
                f"{' and more' if len(dates) > 3 else ''}.",
                symbol,
            )
        )
        rows = rows.drop_duplicates("report_date", keep="last").reset_index(drop=True)

    missing_values = rows[POSITION_COLUMNS].isna().any(axis=1)
    if missing_values.any():
        in_window = bool(missing_values.iloc[-scoring_weeks:].any())
        where = (
            "inside the scoring window"
            if in_window
            else "only before the scoring window"
        )
        issues.append(
            Issue(
                Severity.ERROR if in_window else Severity.WARNING,
                "null_values",
                f"{int(missing_values.sum())} week(s) have missing or non-numeric "
                f"positions, {where}.",
                symbol,
            )
        )

    if (rows[POSITION_COLUMNS].fillna(0) < 0).any().any():
        issues.append(
            Issue(Severity.ERROR, "negative_values", "A position count is negative.", symbol)
        )

    off_tuesday = rows.loc[rows["report_date"].dt.dayofweek != TUESDAY, "report_date"]
    if not off_tuesday.empty:
        shown = ", ".join(
            f"{d.date().isoformat()} ({d.day_name()})" for d in off_tuesday.head(3)
        )
        issues.append(
            Issue(
                Severity.INFO,
                "holiday_shift",
                f"{len(off_tuesday)} report(s) not dated on a Tuesday: {shown}"
                f"{' and more' if len(off_tuesday) > 3 else ''}. Usually a holiday week.",
                symbol,
            )
        )

    gaps = rows["report_date"].diff().dt.days
    for position in range(1, len(rows)):
        gap = gaps.iloc[position]
        before = rows["report_date"].iloc[position - 1].date().isoformat()
        after = rows["report_date"].iloc[position].date().isoformat()
        if gap > NORMAL_GAP_MAX_DAYS:
            missing = max(1, round(gap / 7) - 1)
            in_window = position >= len(rows) - scoring_weeks
            issues.append(
                Issue(
                    Severity.ERROR if in_window else Severity.WARNING,
                    "missing_weeks",
                    f"{missing} week(s) missing between {before} and {after}"
                    f"{'' if in_window else ' (before the scoring window)'}.",
                    symbol,
                )
            )
        elif gap < NORMAL_GAP_MIN_DAYS:
            issues.append(
                Issue(
                    Severity.WARNING,
                    "irregular_spacing",
                    f"Reports on {before} and {after} are only {int(gap)} day(s) apart.",
                    symbol,
                )
            )

    usable = rows[~missing_values].reset_index(drop=True)
    if len(usable) < scoring_weeks:
        issues.append(
            Issue(
                Severity.ERROR,
                "short_history",
                f"Only {len(usable)} usable week(s); at least {scoring_weeks} are "
                f"needed for a full signal (D-001).",
                symbol,
            )
        )

    latest = rows["report_date"].max()
    if latest != overall_latest:
        issues.append(
            Issue(
                Severity.ERROR,
                "date_mismatch",
                f"Latest report is {latest.date().isoformat()}, but other contracts "
                f"have {overall_latest.date().isoformat()}.",
                symbol,
            )
        )

    if len(usable) >= window_weeks:
        issues.extend(_check_zero_range(symbol, usable, window_weeks))
    return issues


def _check_zero_range(
    symbol: str, usable: pd.DataFrame, window_weeks: int
) -> list[Issue]:
    issues: list[Issue] = []
    series = {
        "Speculator": usable["noncomm_long"] - usable["noncomm_short"],
        "Commercial": usable["comm_long"] - usable["comm_short"],
    }
    for label, net in series.items():
        flat: list[str] = []
        current = net.iloc[-window_weeks:]
        if current.max() == current.min():
            flat.append("current")
        if len(net) > window_weeks:
            prior = net.iloc[-window_weeks - 1 : -1]
            if prior.max() == prior.min():
                flat.append("prior-week")
        if flat:
            issues.append(
                Issue(
                    Severity.WARNING,
                    "zero_range",
                    f"{label} net is flat over the {' and '.join(flat)} window "
                    f"({window_weeks} reports), so the index is undefined. "
                    f"The contract is labelled NEUTRAL (D-003).",
                    symbol,
                )
            )
    return issues


def _report(issues: list[Issue]) -> ValidationReport:
    ordered = sorted(
        issues, key=lambda i: (_ORDER[i.severity], i.symbol or "", i.code, i.message)
    )
    return ValidationReport(issues=tuple(ordered))
