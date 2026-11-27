"""Tests for the report renderer and writer. No network, no database."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import src.reporter as reporter
from src.contracts import BY_SYMBOL, CONTRACTS
from src.engine import ContractSignal, Label
from src.macro import CrossPair, MacroReadout, Regime
from src.reporter import (
    CSV_COLUMNS,
    ReportError,
    ReportInputs,
    render_csv,
    render_markdown,
    reports_dir_for,
    write_reports,
)
from src.storage import LabelChange, RegimeChange
from src.validator import Issue, Severity, ValidationReport

DAY = date(2026, 11, 17)
PREVIOUS = date(2026, 11, 10)
FETCHED = datetime(2026, 11, 20, 9, 30, tzinfo=timezone.utc)


def signal(symbol: str, label: Label | None, **kwargs) -> ContractSignal:
    return ContractSignal(
        symbol=symbol, code=BY_SYMBOL[symbol].code, report_date=DAY, label=label, **kwargs
    )


def signals() -> list[ContractSignal]:
    rows = []
    for contract in CONTRACTS:
        rows.append(signal(contract.symbol, Label.NEUTRAL))
    rows[0] = signal(
        "JPY", Label.BEARISH_UNWIND, spec_net=116317, comm_net=-5, wow_flow=-6796,
        spec_index=97.64, comm_index=12.5, prior_spec_index=99.0,
    )
    rows[1] = signal(
        "CHF", Label.EXTREME_LONG, spec_net=-8281, wow_flow=872, spec_index=100.0,
        comm_index=0.0, comm_divergence=True, sign_mismatch=True,
        notes=("Label follows the index; speculators are net short (D-002).",),
    )
    rows[8] = signal("XAU", None, notes=("A position count is negative.",))
    return rows


def readout(**kwargs) -> MacroReadout:
    values = dict(
        report_date=DAY, regime=Regime.MIXED, evidence=(), cross_pairs=(), caveats=(),
    )
    values.update(kwargs)
    return MacroReadout(**values)


def inputs(**overrides) -> ReportInputs:
    values = dict(
        report_date=DAY,
        signals=signals(),
        readout=readout(),
        previous_regime=Regime.RISK_OFF.value,
        previous_date=PREVIOUS,
        label_changes=[LabelChange("ES", "NEUTRAL", "BEARISH TREND")],
        regime_history=[
            RegimeChange(PREVIOUS, None, Regime.RISK_OFF.value, False),
            RegimeChange(DAY, Regime.RISK_OFF.value, Regime.MIXED.value, True),
        ],
        validation=ValidationReport(),
        source="socrata",
        from_cache=False,
        fetched_at=FETCHED,
        fetch_warnings=(),
        thresholds_source="example",
    )
    values.update(overrides)
    return ReportInputs(**values)


# ----------------------------------------------------------------- Markdown
def test_header_names_the_week_source_and_thresholds() -> None:
    text = render_markdown(inputs())
    assert text.startswith("# COT Decision Matrix: positions as of 2026-11-17")
    assert "data: socrata (fresh, fetched 2026-11-20 09:30 UTC)" in text
    assert "thresholds: example defaults" in text


def test_cached_data_and_local_thresholds_are_labelled() -> None:
    text = render_markdown(inputs(from_cache=True, thresholds_source="local"))
    assert "(from cache," in text and "thresholds: local overrides" in text
    assert "thresholds: custom file" in render_markdown(inputs(thresholds_source="/x/y.toml"))


def test_regime_transitions() -> None:
    changed = render_markdown(inputs())
    assert "**MIXED**" in changed
    assert "Changed from RISK-OFF / INSURANCE BID (week of 2026-11-10)." in changed

    same = render_markdown(inputs(previous_regime="MIXED"))
    assert "Unchanged from 2026-11-10 (MIXED)." in same

    first = render_markdown(inputs(previous_regime=None, previous_date=None))
    assert "First recorded week" in first


def test_evidence_and_caveats_are_listed() -> None:
    text = render_markdown(
        inputs(
            readout=readout(
                regime=Regime.RISK_OFF,
                evidence=("XAU: BULLISH TREND", "ZN: BULLISH TREND", "ES: BEARISH TREND"),
                caveats=("Risk-off rests on ZN alone.",),
            )
        )
    )
    assert "Because:\n- XAU: BULLISH TREND" in text
    assert "Caveats:\n- Risk-off rests on ZN alone." in text
    assert "Neither the Risk-Off rule" not in text


def test_mixed_regime_says_neither_rule_is_met() -> None:
    assert "Neither the Risk-Off rule nor the Growth rule is met." in render_markdown(inputs())


def test_matrix_rows_format_numbers_labels_and_flags() -> None:
    text = render_markdown(inputs())
    assert "| JPY | Safe-haven FX | BEARISH UNWIND | 1 | 116,317 | -6,796 | 97.6 | 12.5 |  |" in text
    assert "| CHF | Safe-haven FX | EXTREME LONG | 2 | -8,281 | +872 | 100.0 | 0.0 | comm divergence, sign mismatch |" in text
    assert "| XAU | Commodities | not scored | - | - | - | - | - | not scored |" in text


def test_every_contract_has_a_row() -> None:
    text = render_markdown(inputs())
    for contract in CONTRACTS:
        assert f"| {contract.symbol} |" in text


def test_label_changes_section() -> None:
    assert "Since 2026-11-10:\n\n- **ES**: NEUTRAL → BEARISH TREND" in render_markdown(inputs())
    assert "No label changes since 2026-11-10." in render_markdown(inputs(label_changes=[]))
    assert "No earlier week is recorded yet." in render_markdown(
        inputs(previous_date=None, previous_regime=None, label_changes=[])
    )


def test_a_contract_losing_its_label_reads_as_not_scored() -> None:
    text = render_markdown(inputs(label_changes=[LabelChange("XAU", "BULLISH TREND", None)]))
    assert "- **XAU**: BULLISH TREND → not scored" in text


def test_cross_matrix_section() -> None:
    pairs = (CrossPair("EUR", "JPY", Label.BULLISH_TREND, Label.BEARISH_UNWIND),)
    text = render_markdown(inputs(readout=readout(cross_pairs=pairs)))
    assert "| EUR | JPY | BULLISH TREND | BEARISH UNWIND |" in text
    assert "never paired" in text
    assert "No Bullish currency lines up" in render_markdown(inputs())


def test_regime_history_table() -> None:
    text = render_markdown(inputs())
    assert "| 2026-11-10 | RISK-OFF / INSURANCE BID | first record |" in text
    assert "| 2026-11-17 | MIXED | from RISK-OFF / INSURANCE BID |" in text
    assert "No history recorded yet." in render_markdown(inputs(regime_history=[]))


def test_history_shows_only_the_latest_weeks() -> None:
    history = [
        RegimeChange(date(2026, 1, 6) + (DAY - DAY) + __import__("datetime").timedelta(weeks=i), None if i == 0 else "MIXED", "MIXED", False)
        for i in range(12)
    ]
    text = render_markdown(inputs(regime_history=history))
    assert text.count("| MIXED |") == reporter.HISTORY_WEEKS


def test_data_quality_and_fetch_notes() -> None:
    validation = ValidationReport(
        issues=(Issue(Severity.ERROR, "negative_values", "A position count is negative.", "XAU"),)
    )
    text = render_markdown(inputs(validation=validation, fetch_warnings=("Used the zip fallback.",)))
    assert "1 error(s)" in text and "| error | XAU | negative_values |" in text
    assert "Fetch notes:\n- Used the zip fallback." in text
    assert "no issues found" in render_markdown(inputs())


def test_contract_notes_are_listed_and_pipes_are_escaped() -> None:
    rows = signals()
    rows[2] = signal("USD", Label.NEUTRAL, notes=("a | b",))
    text = render_markdown(inputs(signals=rows))
    assert "## Contract notes" in text
    assert "- **CHF**: Label follows the index; speculators are net short (D-002)." in text
    assert "- **USD**: a / b" in text


def test_no_notes_section_when_there_are_no_notes() -> None:
    rows = [signal(c.symbol, Label.NEUTRAL) for c in CONTRACTS]
    assert "## Contract notes" not in render_markdown(inputs(signals=rows))


def test_limits_section_is_always_present() -> None:
    assert "not financial advice" in render_markdown(inputs())


def test_the_report_never_prints_threshold_numbers() -> None:
    text = render_markdown(inputs())
    for word in ("UNWIND_LOW", "EXTREME_HIGH", "trend_min", "unwind_low"):
        assert word not in text


# --------------------------------------------------------------------- CSV
def parse(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def test_csv_has_one_row_per_contract_with_the_expected_columns() -> None:
    rows = parse(render_csv(signals()))
    assert len(rows) == len(CONTRACTS)
    assert tuple(rows[0].keys()) == CSV_COLUMNS


def test_csv_values() -> None:
    rows = {r["symbol"]: r for r in parse(render_csv(signals()))}
    jpy, chf, xau = rows["JPY"], rows["CHF"], rows["XAU"]
    assert jpy["label"] == "BEARISH UNWIND" and jpy["gate"] == "1"
    assert jpy["spec_net"] == "116317" and jpy["spec_index"] == "97.64"
    assert chf["comm_divergence"] == "1" and chf["sign_mismatch"] == "1"
    assert "D-002" in chf["notes"]
    assert xau["label"] == "" and xau["gate"] == "" and xau["spec_net"] == ""
    assert jpy["code"] == BY_SYMBOL["JPY"].code


def test_csv_keeps_leading_zeros_in_codes() -> None:
    rows = {r["symbol"]: r for r in parse(render_csv(signals()))}
    assert rows["XAU"]["code"].startswith("0")


# ------------------------------------------------------------------- files
def test_write_reports_creates_both_files(tmp_path: Path) -> None:
    paths = write_reports(inputs(), tmp_path / "out")
    assert [p.name for p in paths] == ["latest_matrix.md", "latest_matrix.csv"]
    assert all(p.exists() for p in paths)
    assert paths[0].read_text(encoding="utf-8").startswith("# COT Decision Matrix")
    assert not list((tmp_path / "out").glob("*.tmp"))


def test_writing_again_replaces_the_files(tmp_path: Path) -> None:
    write_reports(inputs(), tmp_path)
    write_reports(inputs(previous_regime=None, previous_date=None), tmp_path)
    assert "First recorded week" in (tmp_path / "latest_matrix.md").read_text(encoding="utf-8")


def test_destinations_follow_the_thresholds() -> None:
    assert reports_dir_for("example") == reporter.PUBLIC_REPORTS_DIR
    assert reports_dir_for("local") == reporter.PRIVATE_REPORTS_DIR
    assert reports_dir_for("/some/file.toml") == reporter.PRIVATE_REPORTS_DIR
    assert reporter.PRIVATE_REPORTS_DIR != reporter.PUBLIC_REPORTS_DIR


def test_the_public_folder_refuses_results_from_other_thresholds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    public = tmp_path / "reports"
    monkeypatch.setattr(reporter, "PUBLIC_REPORTS_DIR", public)
    with pytest.raises(ReportError, match="Refusing"):
        write_reports(inputs(thresholds_source="local"), public)
    assert not public.exists()
    write_reports(inputs(thresholds_source="example"), public)
    assert (public / "latest_matrix.md").exists()


def test_other_folders_accept_any_thresholds(tmp_path: Path) -> None:
    write_reports(inputs(thresholds_source="local"), tmp_path / "anywhere")
    assert (tmp_path / "anywhere" / "latest_matrix.md").exists()
