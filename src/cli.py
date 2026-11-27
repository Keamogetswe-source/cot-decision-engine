"""Command line: fetch, validate, score, record and report in one step.

    python -m src              run the weekly pipeline
    python -m src --refresh    ignore the local cache and fetch again
    python -m src --dry-run    print the report, write nothing

Exit codes: 0 ok, 1 no data, 2 configuration error, 3 ledger or report write
refused, 4 data-quality errors found (only with --strict).
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Sequence

import pandas as pd

from src.config import ConfigError, load_thresholds
from src.engine import compute_metrics, score_week
from src.fetcher import DEFAULT_CACHE_DIR, FetchError, HttpSession, load_positions
from src.macro import read_macro
from src.reporter import (
    ReportError,
    ReportInputs,
    check_reports_destination,
    render_markdown,
    reports_dir_for,
    write_reports,
)
from src.storage import Ledger, LedgerError, check_ledger_destination, ledger_path_for
from src.validator import validate_positions

EXIT_OK, EXIT_NO_DATA, EXIT_CONFIG, EXIT_WRITE_REFUSED, EXIT_DATA_QUALITY = 0, 1, 2, 3, 4


@dataclass(frozen=True)
class Options:
    refresh: bool = False
    dry_run: bool = False
    no_backfill: bool = False
    strict: bool = False
    ledger_path: Path | None = None
    reports_dir: Path | None = None
    config_dir: Path | None = None
    cache_dir: Path | None = None


@dataclass(frozen=True)
class RunSummary:
    report_date: date
    regime: str
    previous_regime: str | None
    scored: int
    total: int
    source: str
    from_cache: bool
    weeks_recorded: int
    ledger: Path | None
    files: tuple[Path, ...]
    validation_errors: int
    markdown: str


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src",
        description="Weekly cross-asset COT decision engine.",
    )
    parser.add_argument("--refresh", action="store_true", help="ignore the local cache and fetch again")
    parser.add_argument("--dry-run", action="store_true", help="print the report; write no files and no ledger")
    parser.add_argument("--no-backfill", action="store_true", help="score only the latest week")
    parser.add_argument("--strict", action="store_true", help="exit with code 4 if the validator finds errors")
    parser.add_argument("--ledger", type=Path, help="ledger file (default depends on the thresholds)")
    parser.add_argument("--reports-dir", type=Path, help="report folder (default depends on the thresholds)")
    parser.add_argument("--config-dir", type=Path, help="folder holding the threshold files")
    parser.add_argument("--cache-dir", type=Path, help="folder for the local data cache")
    return parser


def _earlier_weeks(frame: pd.DataFrame, window_weeks: int, latest: date) -> list[date]:
    """Report dates before ``latest`` where at least one contract has a full window."""
    metrics = compute_metrics(frame, window_weeks)
    full = metrics.loc[metrics["reports"] >= window_weeks, "report_date"]
    return sorted(day.date() for day in set(full) if day.date() < latest)


def run(
    options: Options,
    *,
    session: HttpSession | None = None,
    now: datetime | None = None,
) -> RunSummary:
    """Run the whole pipeline once and return a summary."""
    moment = now or datetime.now(timezone.utc)
    thresholds = load_thresholds(options.config_dir)

    ledger_path = options.ledger_path or ledger_path_for(thresholds)
    if not options.dry_run:
        # Fail before any network call if the destination is not allowed.
        check_ledger_destination(ledger_path, thresholds.source)
        check_reports_destination(
            options.reports_dir or reports_dir_for(thresholds.source), thresholds.source
        )

    result = load_positions(
        refresh=options.refresh,
        cache_dir=options.cache_dir or DEFAULT_CACHE_DIR,
        session=session,
        now=moment,
    )
    frame = result.frame
    validation = validate_positions(
        frame, window_weeks=thresholds.window_weeks, today=moment.date()
    )
    latest_signals = score_week(frame, thresholds, validation=validation)
    latest = latest_signals[0].report_date

    def record(ledger: Ledger, day: date, signals: list) -> None:
        ledger.record_week(
            frame[frame["report_date"] == pd.Timestamp(day)],
            signals,
            read_macro(signals),
            source=result.source,
            fetched_at=result.fetched_at,
            thresholds=thresholds,
            scored_at=moment,
        )

    target = Path(":memory:") if options.dry_run else ledger_path
    weeks = 0
    with Ledger(target) as ledger:
        ledger.upsert_snapshots(frame, source=result.source, fetched_at=result.fetched_at)
        if not options.no_backfill:
            for day in _earlier_weeks(frame, thresholds.window_weeks, latest):
                record(
                    ledger,
                    day,
                    score_week(frame, thresholds, report_date=day, validation=validation),
                )
                weeks += 1
        record(ledger, latest, latest_signals)
        weeks += 1
        previous = ledger.previous_regime(latest)
        changes = ledger.label_changes(latest)
        history = ledger.regime_history()

    readout = read_macro(latest_signals)
    inputs = ReportInputs(
        report_date=latest,
        signals=latest_signals,
        readout=readout,
        previous_regime=previous.regime if previous else None,
        previous_date=previous.report_date if previous else None,
        label_changes=changes,
        regime_history=history,
        validation=validation,
        source=result.source,
        from_cache=result.from_cache,
        fetched_at=result.fetched_at,
        fetch_warnings=result.warnings,
        thresholds_source=thresholds.source,
    )
    files: tuple[Path, ...] = ()
    if not options.dry_run:
        files = tuple(write_reports(inputs, options.reports_dir))

    return RunSummary(
        report_date=latest,
        regime=readout.regime.value,
        previous_regime=inputs.previous_regime,
        scored=sum(1 for s in latest_signals if s.scored),
        total=len(latest_signals),
        source=result.source,
        from_cache=result.from_cache,
        weeks_recorded=weeks,
        ledger=None if options.dry_run else ledger_path,
        files=files,
        validation_errors=len(validation.errors),
        markdown=render_markdown(inputs),
    )


def _print_summary(summary: RunSummary, dry_run: bool) -> None:
    where = "fresh" if not summary.from_cache else "from cache"
    print(f"Report date  : {summary.report_date.isoformat()}")
    regime = summary.regime
    if summary.previous_regime and summary.previous_regime != summary.regime:
        regime += f"  (was {summary.previous_regime})"
    print(f"Regime       : {regime}")
    print(f"Scored       : {summary.scored} of {summary.total} contracts")
    print(f"Data         : {summary.source}, {where}")
    print(f"Data quality : {summary.validation_errors} error(s)")
    if dry_run:
        print("Dry run      : nothing was written")
    else:
        print(f"Weeks saved  : {summary.weeks_recorded} in {summary.ledger.name if summary.ledger else '-'}")
        print("Wrote        : " + ", ".join(str(p) for p in summary.files))


def main(
    argv: Sequence[str] | None = None,
    *,
    session: HttpSession | None = None,
    now: datetime | None = None,
) -> int:
    """Entry point. ``session`` and ``now`` exist so tests can avoid the network."""
    args = build_parser().parse_args(argv)
    options = Options(
        refresh=args.refresh,
        dry_run=args.dry_run,
        no_backfill=args.no_backfill,
        strict=args.strict,
        ledger_path=args.ledger,
        reports_dir=args.reports_dir,
        config_dir=args.config_dir,
        cache_dir=args.cache_dir,
    )
    try:
        summary = run(options, session=session, now=now)
    except FetchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_NO_DATA
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except (LedgerError, ReportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_WRITE_REFUSED

    if options.dry_run:
        print(summary.markdown)
    _print_summary(summary, options.dry_run)
    if options.strict and summary.validation_errors:
        return EXIT_DATA_QUALITY
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
