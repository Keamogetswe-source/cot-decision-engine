"""Tests for the zip fallback, the cache and load_positions. No network: HTTP is faked."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests

from src.fetcher import (
    COLUMNS,
    SOCRATA_URL,
    ZIP_URL,
    FetchError,
    fetch_zip,
    load_positions,
)

XAU = "088691"
ES = "13874A"
T0 = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)
START = date(2026, 2, 11)
ZIP_2025 = ZIP_URL.format(year=2025)
ZIP_2026 = ZIP_URL.format(year=2026)

ZIP_HEADER = [
    "Market and Exchange Names",
    "As of Date in Form YYMMDD",
    "As of Date in Form YYYY-MM-DD",
    "CFTC Contract Market Code",
    "Open Interest (All)",
    "Noncommercial Positions-Long (All)",
    "Noncommercial Positions-Short (All)",
    "Commercial Positions-Long (All)",
    "Commercial Positions-Short (All)",
]


class FakeResponse:
    def __init__(
        self,
        payload: Any = None,
        status_code: int = 200,
        text: str = "",
        content: bytes = b"",
    ) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = text
        self.content = content

    def json(self) -> Any:
        return self._payload


class RoutedSession:
    """Answers by URL. Any URL without a route fails the test loudly."""

    def __init__(self, routes: dict[str, FakeResponse | Exception]) -> None:
        self._routes = routes
        self.calls: list[str] = []

    def get(
        self,
        url: str,
        *,
        params: dict[str, Any],
        headers: dict[str, str],
        timeout: float,
    ) -> Any:
        self.calls.append(url)
        if url not in self._routes:
            raise AssertionError(f"Unexpected request to {url}")
        item = self._routes[url]
        if isinstance(item, Exception):
            raise item
        return item


def zip_row(
    code: str,
    day: str,
    noncomm_long: int = 100,
    noncomm_short: int = 40,
    comm_long: int = 50,
    comm_short: int = 90,
    open_interest: int = 1000,
) -> list[str]:
    return [
        "SOME MARKET - SOME EXCHANGE",
        day.replace("-", "")[2:],
        day,
        code,
        str(open_interest),
        str(noncomm_long),
        str(noncomm_short),
        str(comm_long),
        str(comm_short),
    ]


def make_zip(
    rows: list[list[str]],
    header: list[str] | None = None,
    member: str = "annual.txt",
) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, quoting=csv.QUOTE_ALL)
    writer.writerow(header or ZIP_HEADER)
    writer.writerows(rows)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(member, text.getvalue())
    return buffer.getvalue()


def socrata_row(code: str, day: str, noncomm_long: int = 100) -> dict[str, str]:
    return {
        "report_date_as_yyyy_mm_dd": f"{day}T00:00:00.000",
        "cftc_contract_market_code": code,
        "open_interest_all": "1000",
        "noncomm_positions_long_all": str(noncomm_long),
        "noncomm_positions_short_all": "40",
        "comm_positions_long_all": "50",
        "comm_positions_short_all": "90",
    }


def socrata_ok(*rows: dict[str, str]) -> RoutedSession:
    return RoutedSession({SOCRATA_URL: FakeResponse(list(rows))})


# --------------------------------------------------------------- zip fallback
def test_zip_is_normalized_filtered_and_sorted() -> None:
    content = make_zip(
        [
            zip_row(XAU, "2026-11-10"),
            zip_row(XAU, "2026-01-06"),  # before START
            zip_row(ES, "2026-11-10", noncomm_long=7),
            zip_row("000000", "2026-11-10"),  # not a tracked contract
        ]
    )
    session = RoutedSession({ZIP_2026: FakeResponse(content=content)})
    frame = fetch_zip(START, session=session, today=date(2026, 11, 18))

    assert list(frame.columns) == COLUMNS
    assert list(frame["symbol"]) == ["XAU", "ES"]
    assert frame["code"].iloc[0] == "088691"
    assert frame["noncomm_long"].iloc[1] == 7
    assert frame["report_date"].min() >= pd.Timestamp(START)
    assert session.calls == [ZIP_2026]


def test_zip_reads_every_year_in_the_window() -> None:
    session = RoutedSession(
        {
            ZIP_2025: FakeResponse(content=make_zip([zip_row(XAU, "2025-12-09")])),
            ZIP_2026: FakeResponse(content=make_zip([zip_row(XAU, "2026-01-13")])),
        }
    )
    frame = fetch_zip(date(2025, 12, 1), session=session, today=date(2026, 1, 20))
    assert len(frame) == 2
    assert session.calls == [ZIP_2025, ZIP_2026]


def test_zip_skips_a_missing_new_year_file() -> None:
    session = RoutedSession(
        {
            ZIP_2025: FakeResponse(content=make_zip([zip_row(XAU, "2025-12-30")])),
            ZIP_2026: FakeResponse(status_code=404),
        }
    )
    frame = fetch_zip(date(2025, 12, 1), session=session, today=date(2026, 1, 3))
    assert len(frame) == 1


def test_zip_missing_first_year_is_an_error() -> None:
    session = RoutedSession({ZIP_2026: FakeResponse(status_code=404)})
    with pytest.raises(FetchError, match="no zip file"):
        fetch_zip(START, session=session, today=date(2026, 11, 18))


def test_zip_http_error() -> None:
    session = RoutedSession({ZIP_2026: FakeResponse(status_code=503)})
    with pytest.raises(FetchError, match="HTTP 503"):
        fetch_zip(START, session=session, today=date(2026, 11, 18))


def test_zip_network_error() -> None:
    session = RoutedSession({ZIP_2026: requests.ConnectionError("boom")})
    with pytest.raises(FetchError, match="Could not download"):
        fetch_zip(START, session=session, today=date(2026, 11, 18))


def test_zip_that_is_not_a_zip() -> None:
    session = RoutedSession({ZIP_2026: FakeResponse(content=b"nope")})
    with pytest.raises(FetchError, match="not a valid zip"):
        fetch_zip(START, session=session, today=date(2026, 11, 18))


def test_zip_without_a_data_file() -> None:
    content = make_zip([zip_row(XAU, "2026-11-10")], member="notes.pdf")
    session = RoutedSession({ZIP_2026: FakeResponse(content=content)})
    with pytest.raises(FetchError, match="no data file"):
        fetch_zip(START, session=session, today=date(2026, 11, 18))


def test_zip_missing_columns_lists_what_was_received() -> None:
    header = ["Open Interest" if h == "Open Interest (All)" else h for h in ZIP_HEADER]
    content = make_zip([zip_row(XAU, "2026-11-10")], header=header)
    session = RoutedSession({ZIP_2026: FakeResponse(content=content)})
    with pytest.raises(FetchError, match="missing expected columns") as info:
        fetch_zip(START, session=session, today=date(2026, 11, 18))
    assert "Open Interest (All)" in str(info.value)
    assert "Columns received" in str(info.value)


# ------------------------------------------------------------ load_positions
def test_load_uses_socrata_and_writes_the_cache(tmp_path: Path) -> None:
    session = socrata_ok(socrata_row(XAU, "2026-11-10"))
    result = load_positions(START, session=session, cache_dir=tmp_path, now=T0)

    assert result.source == "socrata"
    assert not result.from_cache
    assert result.warnings == ()
    assert (tmp_path / "legacy_futures_only.csv").exists()
    assert (tmp_path / "legacy_futures_only.meta.json").exists()


def test_second_call_is_served_from_the_cache(tmp_path: Path) -> None:
    first = load_positions(
        START, session=socrata_ok(socrata_row(XAU, "2026-11-10")), cache_dir=tmp_path, now=T0
    )
    offline = RoutedSession({})
    second = load_positions(
        START, session=offline, cache_dir=tmp_path, now=T0 + timedelta(hours=1)
    )

    assert second.from_cache
    assert second.source == "socrata"
    assert offline.calls == []
    pd.testing.assert_frame_equal(first.frame, second.frame)
    assert list(second.frame["code"]) == [XAU]  # leading zero survives the CSV


def test_refresh_bypasses_the_cache(tmp_path: Path) -> None:
    load_positions(
        START, session=socrata_ok(socrata_row(XAU, "2026-11-10")), cache_dir=tmp_path, now=T0
    )
    session = socrata_ok(socrata_row(XAU, "2026-11-10"))
    result = load_positions(
        START, refresh=True, session=session, cache_dir=tmp_path, now=T0
    )
    assert not result.from_cache
    assert session.calls == [SOCRATA_URL]


def test_stale_cache_is_refetched(tmp_path: Path) -> None:
    load_positions(
        START, session=socrata_ok(socrata_row(XAU, "2026-11-10")), cache_dir=tmp_path, now=T0
    )
    session = socrata_ok(socrata_row(XAU, "2026-11-10"))
    result = load_positions(
        START, session=session, cache_dir=tmp_path, now=T0 + timedelta(hours=13)
    )
    assert not result.from_cache
    assert session.calls == [SOCRATA_URL]


def test_cache_is_not_used_for_an_earlier_start(tmp_path: Path) -> None:
    load_positions(
        date(2026, 6, 1),
        session=socrata_ok(socrata_row(XAU, "2026-11-10")),
        cache_dir=tmp_path,
        now=T0,
    )
    session = socrata_ok(socrata_row(XAU, "2026-11-10"))
    result = load_positions(
        date(2026, 1, 1), session=session, cache_dir=tmp_path, now=T0
    )
    assert not result.from_cache
    assert session.calls == [SOCRATA_URL]


def test_cache_is_filtered_to_the_requested_codes_and_start(tmp_path: Path) -> None:
    load_positions(
        START,
        session=socrata_ok(
            socrata_row(XAU, "2026-03-03"),
            socrata_row(XAU, "2026-11-10"),
            socrata_row(ES, "2026-11-10"),
        ),
        cache_dir=tmp_path,
        now=T0,
    )
    result = load_positions(
        date(2026, 6, 1),
        [XAU],
        session=RoutedSession({}),
        cache_dir=tmp_path,
        now=T0,
    )
    assert result.from_cache
    assert list(result.frame["code"]) == [XAU]
    assert list(result.frame["report_date"]) == [pd.Timestamp("2026-11-10")]


def test_falls_back_to_zip_when_socrata_fails(tmp_path: Path) -> None:
    routes: dict[str, FakeResponse | Exception] = {
        SOCRATA_URL: FakeResponse(status_code=500, text="down"),
        ZIP_2026: FakeResponse(content=make_zip([zip_row(XAU, "2026-11-10")])),
    }
    result = load_positions(
        START, session=RoutedSession(routes), cache_dir=tmp_path, now=T0
    )

    assert result.source == "zip"
    assert result.warnings and "zip fallback" in result.warnings[0]

    cached = load_positions(START, session=RoutedSession({}), cache_dir=tmp_path, now=T0)
    assert cached.from_cache
    assert cached.source == "zip"
    assert cached.warnings == result.warnings


def test_empty_socrata_result_also_falls_back(tmp_path: Path) -> None:
    routes: dict[str, FakeResponse | Exception] = {
        SOCRATA_URL: FakeResponse([]),
        ZIP_2026: FakeResponse(content=make_zip([zip_row(XAU, "2026-11-10")])),
    }
    result = load_positions(
        START, session=RoutedSession(routes), cache_dir=tmp_path, now=T0
    )
    assert result.source == "zip"
    assert "no rows" in result.warnings[0]


def test_both_sources_failing_raises_and_caches_nothing(tmp_path: Path) -> None:
    routes: dict[str, FakeResponse | Exception] = {
        SOCRATA_URL: FakeResponse(status_code=500, text="down"),
        ZIP_2026: FakeResponse(status_code=503),
    }
    with pytest.raises(FetchError, match="All sources failed") as info:
        load_positions(START, session=RoutedSession(routes), cache_dir=tmp_path, now=T0)
    assert "HTTP 500" in str(info.value)
    assert "HTTP 503" in str(info.value)
    assert list(tmp_path.iterdir()) == []


def test_damaged_cache_is_ignored(tmp_path: Path) -> None:
    load_positions(
        START, session=socrata_ok(socrata_row(XAU, "2026-11-10")), cache_dir=tmp_path, now=T0
    )
    (tmp_path / "legacy_futures_only.csv").write_text("not,a,cache\n1,2,3\n")

    session = socrata_ok(socrata_row(XAU, "2026-11-10"))
    result = load_positions(START, session=session, cache_dir=tmp_path, now=T0)
    assert not result.from_cache
    assert session.calls == [SOCRATA_URL]


def test_damaged_metadata_is_ignored(tmp_path: Path) -> None:
    load_positions(
        START, session=socrata_ok(socrata_row(XAU, "2026-11-10")), cache_dir=tmp_path, now=T0
    )
    (tmp_path / "legacy_futures_only.meta.json").write_text("{")

    session = socrata_ok(socrata_row(XAU, "2026-11-10"))
    result = load_positions(START, session=session, cache_dir=tmp_path, now=T0)
    assert not result.from_cache


def test_unwritable_cache_is_a_warning_not_a_crash(tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("this is a file, not a folder")
    result = load_positions(
        START,
        session=socrata_ok(socrata_row(XAU, "2026-11-10")),
        cache_dir=blocked,
        now=T0,
    )
    assert result.source == "socrata"
    assert any("Could not write the cache" in w for w in result.warnings)


def test_load_rejects_invalid_codes(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        load_positions(START, ["bad"], session=RoutedSession({}), cache_dir=tmp_path, now=T0)
