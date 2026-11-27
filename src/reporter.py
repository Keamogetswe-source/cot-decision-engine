"""Render the weekly report as Markdown and CSV.

Text in, text out. The only file work is writing the two report files, and the
public ``reports/`` folder only accepts results made with the shipped example
thresholds (D-016). The report never prints threshold values.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Sequence

from src.contracts import BY_SYMBOL
from src.engine import ContractSignal
from src.macro import MacroReadout
from src.storage import PUBLIC_THRESHOLDS_SOURCE, LabelChange, RegimeChange
from src.validator import ValidationReport

REPO_ROOT = Path(__file__).resolve().parent.parent
PUBLIC_REPORTS_DIR = REPO_ROOT / "reports"
PRIVATE_REPORTS_DIR = PUBLIC_REPORTS_DIR / "local"
MARKDOWN_NAME = "latest_matrix.md"
CSV_NAME = "latest_matrix.csv"
HISTORY_WEEKS = 8

CSV_COLUMNS = (
    "report_date", "symbol", "code", "label", "gate", "spec_net", "comm_net",
    "wow_flow", "spec_index", "comm_index", "prior_spec_index",
    "comm_divergence", "sign_mismatch", "notes",
)


class ReportError(RuntimeError):
    """A report could not be written."""


@dataclass(frozen=True)
class ReportInputs:
    """Everything one weekly report is built from."""

    report_date: date
    signals: Sequence[ContractSignal]
    readout: MacroReadout
    previous_regime: str | None
    previous_date: date | None
    label_changes: Sequence[LabelChange]
    regime_history: Sequence[RegimeChange]
    validation: ValidationReport
    source: str
    from_cache: bool
    fetched_at: datetime
    fetch_warnings: Sequence[str]
    thresholds_source: str


def reports_dir_for(thresholds_source: str) -> Path:
    """The public folder for the shipped example thresholds, a private one otherwise."""
    if thresholds_source == PUBLIC_THRESHOLDS_SOURCE:
        return PUBLIC_REPORTS_DIR
    return PRIVATE_REPORTS_DIR


def check_reports_destination(directory: Path | str, thresholds_source: str) -> None:
    """Raise ReportError if results from these thresholds may not go to ``directory``."""
    if (
        Path(directory).resolve() == PUBLIC_REPORTS_DIR.resolve()
        and thresholds_source != PUBLIC_THRESHOLDS_SOURCE
    ):
        raise ReportError(
            "Refusing to write results from non-example thresholds into the public "
            f"reports folder. Use {PRIVATE_REPORTS_DIR.name}/ instead (see reports_dir_for)."
        )


# --------------------------------------------------------------- formatting
def _cell(text: object) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def _num(value: int | None, signed: bool = False) -> str:
    if value is None:
        return "-"
    return f"{value:+,}" if signed else f"{value:,}"


def _index(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def _label(value: str | None) -> str:
    return "not scored" if value is None else value


def _thresholds_label(source: str) -> str:
    if source == PUBLIC_THRESHOLDS_SOURCE:
        return "example defaults"
    if source == "local":
        return "local overrides"
    return "custom file"


def _flags(signal: ContractSignal) -> str:
    if not signal.scored:
        return "not scored"
    flags = []
    if signal.comm_divergence:
        flags.append("comm divergence")
    if signal.sign_mismatch:
        flags.append("sign mismatch")
    return ", ".join(flags)


# ----------------------------------------------------------------- markdown
def render_markdown(inputs: ReportInputs) -> str:
    """The full weekly report as Markdown."""
    lines: list[str] = []
    add = lines.append
    readout = inputs.readout

    add(f"# COT Decision Matrix: positions as of {inputs.report_date.isoformat()}")
    add("")
    cache_note = "from cache" if inputs.from_cache else "fresh"
    add(
        f"CFTC Legacy Futures-Only · data: {inputs.source} ({cache_note}, fetched "
        f"{inputs.fetched_at.strftime('%Y-%m-%d %H:%M')} UTC) · thresholds: "
        f"{_thresholds_label(inputs.thresholds_source)}"
    )
    add("")

    add("## Macro regime")
    add("")
    add(f"**{readout.regime.value}**")
    add("")
    if inputs.previous_regime is None or inputs.previous_date is None:
        add("First recorded week, so there is no previous regime to compare.")
    elif inputs.previous_regime == readout.regime.value:
        add(f"Unchanged from {inputs.previous_date.isoformat()} ({inputs.previous_regime}).")
    else:
        add(
            f"Changed from {inputs.previous_regime} "
            f"(week of {inputs.previous_date.isoformat()})."
        )
    add("")
    if readout.evidence:
        add("Because:")
        for item in readout.evidence:
            add(f"- {item}")
    else:
        add("Neither the Risk-Off rule nor the Growth rule is met.")
    if readout.caveats:
        add("")
        add("Caveats:")
        for item in readout.caveats:
            add(f"- {item}")
    add("")

    add("## Contract matrix")
    add("")
    add("| Contract | Group | Label | Gate | Spec net | WoW flow | Spec index | Comm index | Flags |")
    add("|---|---|---|---|---|---|---|---|---|")
    for s in inputs.signals:
        group = BY_SYMBOL[s.symbol].group.value if s.symbol in BY_SYMBOL else ""
        add(
            f"| {s.symbol} | {_cell(group)} | {_label(s.label.value if s.label else None)} "
            f"| {s.gate or '-'} | {_num(s.spec_net)} | {_num(s.wow_flow, signed=True)} "
            f"| {_index(s.spec_index)} | {_index(s.comm_index)} | {_cell(_flags(s))} |"
        )
    add("")

    add("## Label changes")
    add("")
    if inputs.previous_date is None:
        add("No earlier week is recorded yet.")
    elif not inputs.label_changes:
        add(f"No label changes since {inputs.previous_date.isoformat()}.")
    else:
        add(f"Since {inputs.previous_date.isoformat()}:")
        add("")
        for change in inputs.label_changes:
            add(f"- **{change.symbol}**: {_label(change.previous)} → {_label(change.current)}")
    add("")

    add("## FX cross matrix")
    add("")
    if readout.cross_pairs:
        add(
            "A Bullish currency lined up against a Bearish one. Commodities, equities "
            "and bonds are never paired."
        )
        add("")
        add("| Long | Short | Long label | Short label |")
        add("|---|---|---|---|")
        for pair in readout.cross_pairs:
            add(f"| {pair.long} | {pair.short} | {pair.long_label.value} | {pair.short_label.value} |")
    else:
        add("No Bullish currency lines up against a Bearish one this week.")
    add("")

    add("## Regime history")
    add("")
    history = list(inputs.regime_history)[-HISTORY_WEEKS:]
    if history:
        add("| Week | Regime | Change |")
        add("|---|---|---|")
        for entry in history:
            if entry.previous is None:
                change = "first record"
            elif entry.changed:
                change = f"from {entry.previous}"
            else:
                change = ""
            add(f"| {entry.report_date.isoformat()} | {entry.current} | {_cell(change)} |")
    else:
        add("No history recorded yet.")
    add("")

    add("## Data quality")
    add("")
    add(inputs.validation.to_markdown())
    if inputs.fetch_warnings:
        add("")
        add("Fetch notes:")
        for item in inputs.fetch_warnings:
            add(f"- {_cell(item)}")
    add("")

    noted = [s for s in inputs.signals if s.notes]
    if noted:
        add("## Contract notes")
        add("")
        for s in noted:
            for note in s.notes:
                add(f"- **{s.symbol}**: {_cell(note)}")
        add("")

    add("## Limits")
    add("")
    add(
        "Positions are as of Tuesday and published three days later. Labels describe "
        "how large speculators are positioned. They are not price forecasts, and this "
        "is an educational project, not financial advice."
    )
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------- CSV
def render_csv(signals: Sequence[ContractSignal]) -> str:
    """One row per contract: label, metrics, flags and notes."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for s in signals:
        writer.writerow(
            [
                s.report_date.isoformat(),
                s.symbol,
                s.code,
                s.label.value if s.label else "",
                s.gate if s.gate is not None else "",
                "" if s.spec_net is None else s.spec_net,
                "" if s.comm_net is None else s.comm_net,
                "" if s.wow_flow is None else s.wow_flow,
                "" if s.spec_index is None else round(s.spec_index, 2),
                "" if s.comm_index is None else round(s.comm_index, 2),
                "" if s.prior_spec_index is None else round(s.prior_spec_index, 2),
                int(s.comm_divergence),
                int(s.sign_mismatch),
                " | ".join(s.notes),
            ]
        )
    return buffer.getvalue()


# ------------------------------------------------------------------- files
def _atomic_write(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    temporary.replace(path)


def write_reports(inputs: ReportInputs, out_dir: Path | None = None) -> list[Path]:
    """Write ``latest_matrix.md`` and ``latest_matrix.csv``; returns their paths."""
    directory = out_dir or reports_dir_for(inputs.thresholds_source)
    check_reports_destination(directory, inputs.thresholds_source)
    directory.mkdir(parents=True, exist_ok=True)
    markdown_path = directory / MARKDOWN_NAME
    csv_path = directory / CSV_NAME
    _atomic_write(markdown_path, render_markdown(inputs))
    _atomic_write(csv_path, render_csv(inputs.signals))
    return [markdown_path, csv_path]
