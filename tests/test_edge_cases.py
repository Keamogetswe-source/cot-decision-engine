"""Edge cases that close the remaining coverage gaps."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests

import src.fetcher as fetcher
from src.cli import RunSummary, _print_summary
from src.config import CONFIG_DIR, EXAMPLE_NAME, load_thresholds_file
from src.contracts import BY_CODE, BY_SYMBOL, all_codes
from src.fetcher import (
    COLUMNS,
    FIELD_MAP,
    SOCRATA_URL,
    ZIP_URL,
    FetchError,
    fetch_socrata,
    fetch_zip,
    load_positions,
)
from src.storage import Ledger
from src.validator import validate_positions

XAU = BY_SYMBOL["XAU"].code
ES = BY_SYMBOL["ES"].code
NOW = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)
START = date(2026, 2, 11)
ZIP_2026 = ZIP_URL.format(year=2026)


# ------------------------------------------------------------------ helpers
class FakeResponse:
    def __init__(self, payload: Any = None, status_code: int = 200, text: str = "", content: bytes = b"") -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = text
        self.content = content

    def json(self) -> Any:
        return self._payload


class RoutedSession:
    def __init__(self, routes: dict[str, FakeResponse]) -> None:
        self._routes = routes
        self.calls: list[str] = []

    def get(self, url: str, *, params: dict, headers: dict, timeout: float) -> Any:
        self.calls.append(url)
        if url not in self._routes:
            raise AssertionError(f"Unexpected request to {url}")
        return self._routes[url]


class OwnSession:
    """Stands in for requests.Session when the fetcher makes its own."""

    instances: list["OwnSession"] = []
    routes: dict[str, FakeResponse] = {}

    def __init__(self) -> None:
        self.closed = False
        OwnSession.instances.append(self)

    def get(self, url: str, *, params: dict, headers: dict, timeout: float) -> Any:
        return OwnSession.routes[url]

    def close(self) -> None:
        self.closed = True


def socrata_row(code: str, day: str) -> dict[str, str]:
    return {
        "report_date_as_yyyy_mm_dd": f"{day}T00:00:00.000",
        "cftc_contract_market_code": code,
        "open_interest_all": "1000",
        "noncomm_positions_long_all": "100",
        "noncomm_positions_short_all": "40",
        "comm_positions_long_all": "50",
        "comm_positions_short_all": "90",
    }


def zip_row(code: str, day: str) -> list[str]:
    return ["SOME MARKET", day, code, "100", "40", "50", "90", "1000"]


def make_zip(rows: list[list[str]]) -> bytes:
    header = ["Market and Exchange Names", fetcher.ZIP_DATE_FIELD, fetcher.ZIP_CODE_FIELD, *fetcher.ZIP_FIELD_MAP]
    text = io.StringIO()
    writer = csv.writer(text, quoting=csv.QUOTE_ALL)
    writer.writerow(header)
    writer.writerows(rows)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("annual.txt", text.getvalue())
    return buffer.getvalue()


def socrata_ok(code: str = XAU) -> RoutedSession:
    return RoutedSession({SOCRATA_URL: FakeResponse([socrata_row(code, "2026-11-10")])})


# ------------------------------------------------------------------ fetcher
def test_a_zip_with_no_tracked_contracts_is_empty_and_counts_as_a_failed_source(tmp_path: Path) -> None:
    content = make_zip([zip_row("000000", "2026-11-10")])
    frame = fetch_zip(START, session=RoutedSession({ZIP_2026: FakeResponse(content=content)}), today=date(2026, 11, 18))
    assert frame.empty and list(frame.columns) == COLUMNS

    routes = {
        SOCRATA_URL: FakeResponse(status_code=500, text="down"),
        ZIP_2026: FakeResponse(content=content),
    }
    with pytest.raises(FetchError, match="All sources failed") as info:
        load_positions(START, session=RoutedSession(routes), cache_dir=tmp_path, now=NOW)
    assert "no rows" in str(info.value)


def test_sessions_the_fetcher_creates_are_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    OwnSession.instances = []
    OwnSession.routes = {
        SOCRATA_URL: FakeResponse([socrata_row(XAU, "2026-11-10")]),
        ZIP_2026: FakeResponse(content=make_zip([zip_row(XAU, "2026-11-10")])),
    }
    monkeypatch.setattr(requests, "Session", OwnSession)

    fetch_socrata(START)
    fetch_zip(START, today=date(2026, 11, 18))
    load_positions(START, cache_dir=tmp_path, now=NOW)

    assert len(OwnSession.instances) == 3
    assert all(session.closed for session in OwnSession.instances)


def test_endless_full_pages_stop_with_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetcher, "MAX_PAGES", 3)
    session = socrata_ok()
    with pytest.raises(FetchError, match="Stopped after 3 pages"):
        fetch_socrata(START, session=session, page_size=1)
    assert len(session.calls) == 3


def test_an_empty_data_file_in_a_zip_is_a_fetch_error() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("annual.txt", "")
    session = RoutedSession({ZIP_2026: FakeResponse(content=buffer.getvalue())})
    with pytest.raises(FetchError, match="could not be parsed"):
        fetch_zip(START, session=session, today=date(2026, 11, 18))


def test_a_cache_timestamp_without_a_timezone_is_read_as_utc(tmp_path: Path) -> None:
    load_positions(START, session=socrata_ok(), cache_dir=tmp_path, now=NOW)
    meta_path = tmp_path / "legacy_futures_only.meta.json"
    meta = json.loads(meta_path.read_text())
    meta["fetched_at"] = meta["fetched_at"].replace("+00:00", "")
    meta_path.write_text(json.dumps(meta))

    again = load_positions(START, session=RoutedSession({}), cache_dir=tmp_path, now=NOW + timedelta(hours=1))
    assert again.from_cache


def test_a_cache_with_the_wrong_row_count_is_ignored(tmp_path: Path) -> None:
    load_positions(START, session=socrata_ok(), cache_dir=tmp_path, now=NOW)
    meta_path = tmp_path / "legacy_futures_only.meta.json"
    meta = json.loads(meta_path.read_text())
    meta["rows"] += 5
    meta_path.write_text(json.dumps(meta))

    session = socrata_ok()
    again = load_positions(START, session=session, cache_dir=tmp_path, now=NOW)
    assert not again.from_cache and session.calls == [SOCRATA_URL]


def test_a_cache_that_has_nothing_for_the_request_is_refetched(tmp_path: Path) -> None:
    load_positions(START, session=socrata_ok(XAU), cache_dir=tmp_path, now=NOW)
    session = socrata_ok(ES)
    again = load_positions(START, [ES], session=session, cache_dir=tmp_path, now=NOW)
    assert not again.from_cache
    assert session.calls == [SOCRATA_URL]
    assert list(again.frame["code"]) == [ES]


# ---------------------------------------------------------------- validator
VALIDATOR_START = date(2026, 1, 6)


def make_frame(weeks: int = 30) -> pd.DataFrame:
    rows = []
    for code in all_codes():
        for i in range(weeks):
            rows.append(
                {
                    "report_date": pd.Timestamp(VALIDATOR_START + timedelta(weeks=i)),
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


def test_a_frame_with_no_valid_dates_is_one_frame_level_error() -> None:
    frame = make_frame()
    frame["report_date"] = pd.NaT
    report = validate_positions(frame, today=date(2026, 7, 31))
    assert {i.code for i in report.issues} == {"bad_date"}
    assert all(i.symbol is None for i in report.issues)
    assert not report.ok


def test_a_contract_whose_dates_are_all_invalid_is_reported_on_its_own() -> None:
    frame = make_frame()
    frame.loc[frame["code"] == XAU, "report_date"] = pd.NaT
    report = validate_positions(frame, today=date(2026, 7, 31))
    assert {i.code for i in report.issues} == {"bad_date"}
    assert report.blocked_symbols == {"XAU"}


def test_zero_range_with_exactly_one_window_of_history_has_no_prior_week() -> None:
    frame = make_frame(weeks=26)
    mask = frame["code"] == XAU
    frame.loc[mask, "noncomm_long"] = 1000
    frame.loc[mask, "noncomm_short"] = 500
    frame = frame[mask]
    report = validate_positions(frame, codes=[XAU], today=date(2026, 7, 3))
    message = next(i.message for i in report.issues if i.code == "zero_range")
    assert "current" in message and "prior-week" not in message


# ------------------------------------------------------------------ storage
def test_naive_timestamps_are_stored_as_utc(tmp_path: Path) -> None:
    frame = pd.DataFrame(
        [
            {
                "report_date": pd.Timestamp("2026-11-10"), "code": XAU, "symbol": "XAU",
                "noncomm_long": 1, "noncomm_short": 2, "comm_long": 3, "comm_short": 4, "open_interest": 5,
            }
        ],
        columns=COLUMNS,
    )
    path = tmp_path / "ledger.db"
    with Ledger(path) as ledger:
        ledger.upsert_snapshots(frame, source="socrata", fetched_at=datetime(2026, 11, 20, 9, 0))
    import sqlite3

    connection = sqlite3.connect(path)
    try:
        stamp = connection.execute("SELECT fetched_at FROM cot_snapshots").fetchone()[0]
    finally:
        connection.close()
    assert stamp == "2026-11-20T09:00:00+00:00"


# ------------------------------------------------------------ config and cli
def test_a_custom_threshold_file_reports_its_own_path_as_the_source(tmp_path: Path) -> None:
    custom = tmp_path / "mine.toml"
    custom.write_text((CONFIG_DIR / EXAMPLE_NAME).read_text())
    assert load_thresholds_file(custom).source == str(custom)


def test_the_summary_mentions_the_previous_regime_only_when_it_changed(capsys: pytest.CaptureFixture[str]) -> None:
    def summary(previous: str | None) -> RunSummary:
        return RunSummary(
            report_date=date(2026, 11, 17), regime="MIXED", previous_regime=previous,
            scored=12, total=12, source="socrata", from_cache=False, weeks_recorded=15,
            ledger=Path("data/ledger.db"), files=(Path("reports/latest_matrix.md"),),
            validation_errors=0, markdown="",
        )

    _print_summary(summary("RISK-OFF / INSURANCE BID"), dry_run=False)
    assert "(was RISK-OFF / INSURANCE BID)" in capsys.readouterr().out

    _print_summary(summary("MIXED"), dry_run=False)
    assert "(was" not in capsys.readouterr().out
