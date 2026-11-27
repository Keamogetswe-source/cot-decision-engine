"""End-to-end tests of the command line with a fake CFTC API. No network."""

from __future__ import annotations

import shutil
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

import src.reporter as reporter
import src.storage as storage
from src.cli import build_parser, main
from src.config import CONFIG_DIR, EXAMPLE_NAME, LOCAL_NAME
from src.contracts import CONTRACTS
from src.fetcher import SOCRATA_URL, ZIP_URL

START = date(2026, 2, 17)  # a Tuesday
NOW = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)  # a Friday


class FakeResponse:
    def __init__(self, payload: Any = None, status_code: int = 200, text: str = "", content: bytes = b"") -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = text
        self.content = content

    def json(self) -> Any:
        return self._payload


class RoutedSession:
    """Answers by URL. Any URL without a route fails the test."""

    def __init__(self, routes: dict[str, FakeResponse]) -> None:
        self._routes = routes
        self.calls: list[str] = []

    def get(self, url: str, *, params: dict, headers: dict, timeout: float) -> Any:
        self.calls.append(url)
        if url not in self._routes:
            raise AssertionError(f"Unexpected request to {url}")
        return self._routes[url]


def socrata_rows(weeks: int = 40, bad_symbol: str | None = None) -> list[dict[str, str]]:
    rows = []
    for k, contract in enumerate(CONTRACTS):
        for i in range(weeks):
            day = START + timedelta(weeks=i)
            short = 700 + 11 * ((i * (k + 3)) % 9)
            if contract.symbol == bad_symbol and i == weeks - 1:
                short = -5
            rows.append(
                {
                    "report_date_as_yyyy_mm_dd": f"{day.isoformat()}T00:00:00.000",
                    "cftc_contract_market_code": contract.code,
                    "open_interest_all": "6000",
                    "noncomm_positions_long_all": str(1000 + 17 * i + 31 * k),
                    "noncomm_positions_short_all": str(short),
                    "comm_positions_long_all": str(900 + 5 * i),
                    "comm_positions_short_all": str(950 + 9 * ((i + k) % 7)),
                }
            )
    return rows


def api(weeks: int = 40, **kwargs) -> RoutedSession:
    return RoutedSession({SOCRATA_URL: FakeResponse(socrata_rows(weeks, **kwargs))})


@pytest.fixture
def paths(tmp_path: Path) -> dict[str, Path]:
    config = tmp_path / "config"
    config.mkdir()
    shutil.copy(CONFIG_DIR / EXAMPLE_NAME, config / EXAMPLE_NAME)
    return {
        "config": config,
        "cache": tmp_path / "cache",
        "ledger": tmp_path / "ledger.db",
        "reports": tmp_path / "reports",
    }


def argv(paths: dict[str, Path], *extra: str) -> list[str]:
    return [
        "--config-dir", str(paths["config"]),
        "--cache-dir", str(paths["cache"]),
        "--ledger", str(paths["ledger"]),
        "--reports-dir", str(paths["reports"]),
        *extra,
    ]


def count(path: Path, table: str) -> int:
    connection = sqlite3.connect(path)
    try:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        connection.close()


# ----------------------------------------------------------------- happy path
def test_a_run_writes_the_ledger_and_the_reports(paths, capsys) -> None:
    assert main(argv(paths), session=api(), now=NOW) == 0

    assert (paths["reports"] / "latest_matrix.md").exists()
    assert (paths["reports"] / "latest_matrix.csv").exists()
    text = (paths["reports"] / "latest_matrix.md").read_text(encoding="utf-8")
    assert text.startswith("# COT Decision Matrix: positions as of 2026-11-17")
    assert "thresholds: example defaults" in text

    # 40 weeks x 12 contracts; weeks with a full 26-report window: 15.
    assert count(paths["ledger"], "cot_snapshots") == 480
    assert count(paths["ledger"], "weekly_signals") == 15 * 12
    assert count(paths["ledger"], "weekly_regimes") == 15

    out = capsys.readouterr().out
    assert "Report date  : 2026-11-17" in out and "Weeks saved  : 15" in out


def test_running_again_changes_nothing_and_uses_the_cache(paths) -> None:
    assert main(argv(paths), session=api(), now=NOW) == 0
    offline = RoutedSession({})
    assert main(argv(paths), session=offline, now=NOW + timedelta(hours=1)) == 0

    assert offline.calls == []
    assert count(paths["ledger"], "cot_snapshots") == 480
    assert count(paths["ledger"], "weekly_signals") == 180
    assert count(paths["ledger"], "weekly_regimes") == 15


def test_refresh_fetches_again(paths) -> None:
    main(argv(paths), session=api(), now=NOW)
    again = api()
    assert main(argv(paths, "--refresh"), session=again, now=NOW) == 0
    assert again.calls == [SOCRATA_URL]


def test_a_new_week_is_added_and_compared_with_the_previous_one(paths) -> None:
    main(argv(paths), session=api(weeks=39), now=NOW - timedelta(days=7))
    assert count(paths["ledger"], "weekly_regimes") == 14

    assert main(argv(paths, "--refresh"), session=api(weeks=40), now=NOW) == 0
    assert count(paths["ledger"], "weekly_regimes") == 15
    text = (paths["reports"] / "latest_matrix.md").read_text(encoding="utf-8")
    assert "2026-11-10" in text.split("## Contract matrix")[0]  # the comparison week
    assert "First recorded week" not in text


def test_no_backfill_records_only_the_latest_week(paths) -> None:
    assert main(argv(paths, "--no-backfill"), session=api(), now=NOW) == 0
    assert count(paths["ledger"], "weekly_signals") == 12
    assert count(paths["ledger"], "weekly_regimes") == 1
    assert "First recorded week" in (paths["reports"] / "latest_matrix.md").read_text(encoding="utf-8")


def test_dry_run_prints_the_report_and_writes_nothing(paths, capsys) -> None:
    assert main(argv(paths, "--dry-run"), session=api(), now=NOW) == 0
    out = capsys.readouterr().out
    assert "# COT Decision Matrix" in out and "Dry run      : nothing was written" in out
    assert not paths["reports"].exists()
    assert not paths["ledger"].exists()


def test_the_dry_run_report_still_shows_regime_history(paths, capsys) -> None:
    main(argv(paths, "--dry-run"), session=api(), now=NOW)
    out = capsys.readouterr().out
    assert "## Regime history" in out and "| 2026-11-17 |" in out


# ----------------------------------------------------------------- failures
def test_no_data_exits_with_code_1(paths, capsys) -> None:
    session = RoutedSession(
        {
            SOCRATA_URL: FakeResponse(status_code=500, text="down"),
            ZIP_URL.format(year=2026): FakeResponse(status_code=503),
        }
    )
    assert main(argv(paths), session=session, now=NOW) == 1
    assert "error:" in capsys.readouterr().err
    assert not paths["ledger"].exists() and not paths["reports"].exists()


def test_a_bad_config_exits_with_code_2_before_any_request(paths, capsys) -> None:
    (paths["config"] / EXAMPLE_NAME).write_text("window_weeks = \n")
    offline = RoutedSession({})
    assert main(argv(paths), session=offline, now=NOW) == 2
    assert offline.calls == [] and "error:" in capsys.readouterr().err


def test_the_public_ledger_is_refused_before_any_request(paths, monkeypatch, capsys) -> None:
    shutil.copy(CONFIG_DIR / EXAMPLE_NAME, paths["config"] / LOCAL_NAME)  # source becomes "local"
    monkeypatch.setattr(storage, "PUBLIC_LEDGER", paths["ledger"])
    offline = RoutedSession({})
    assert main(argv(paths), session=offline, now=NOW) == 3
    assert offline.calls == [] and "Refusing" in capsys.readouterr().err


def test_the_public_reports_folder_is_refused_before_any_request(paths, monkeypatch, capsys) -> None:
    shutil.copy(CONFIG_DIR / EXAMPLE_NAME, paths["config"] / LOCAL_NAME)
    monkeypatch.setattr(reporter, "PUBLIC_REPORTS_DIR", paths["reports"])
    offline = RoutedSession({})
    assert main(argv(paths), session=offline, now=NOW) == 3
    assert offline.calls == [] and "Refusing" in capsys.readouterr().err


def test_local_thresholds_may_use_other_destinations(paths) -> None:
    shutil.copy(CONFIG_DIR / EXAMPLE_NAME, paths["config"] / LOCAL_NAME)
    assert main(argv(paths), session=api(), now=NOW) == 0
    assert "thresholds: local overrides" in (paths["reports"] / "latest_matrix.md").read_text(encoding="utf-8")


def test_strict_exits_with_code_4_on_data_errors_but_still_reports(paths) -> None:
    assert main(argv(paths, "--strict"), session=api(bad_symbol="XAU"), now=NOW) == 4
    text = (paths["reports"] / "latest_matrix.md").read_text(encoding="utf-8")
    assert "| XAU | Commodities | not scored |" in text
    assert "negative_values" in text


def test_without_strict_data_errors_do_not_fail_the_run(paths) -> None:
    assert main(argv(paths), session=api(bad_symbol="XAU"), now=NOW) == 0


def test_parser_defaults() -> None:
    args = build_parser().parse_args([])
    assert not (args.refresh or args.dry_run or args.no_backfill or args.strict)
    assert args.ledger is None and args.reports_dir is None
