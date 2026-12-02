# Institutional Macro Flow & COT Decision Engine

[![Tests](https://github.com/Keamogetswe-source/cot-decision-engine/actions/workflows/tests.yml/badge.svg)](https://github.com/Keamogetswe-source/cot-decision-engine/actions/workflows/tests.yml)
[![Weekly report](https://github.com/Keamogetswe-source/cot-decision-engine/actions/workflows/weekly_cot.yml/badge.svg)](https://github.com/Keamogetswe-source/cot-decision-engine/actions/workflows/weekly_cot.yml)

A weekly cross-asset decision engine in Python. It reads CFTC Commitments of Traders (Legacy Futures-Only) data for 12 markets, classifies how large speculators are positioned, and summarises the result as a macro regime. A GitHub Actions job runs it every Saturday and commits the report.

**Latest report:** [`reports/latest_matrix.md`](reports/latest_matrix.md)

## The idea

Most COT tools read one currency pair at a time. This one reads institutional futures flow the way an insurance underwriter prices systemic risk: where are large players paying for protection against geopolitical shocks, inflation or slowdown?

- **Commodities as barometers:** Gold (`XAU`) and Crude Oil (`WTI`)
- **Safe-haven vs. cyclical FX:** `JPY` and `CHF` against `USD` and `GBP`
- **Equities vs. bonds:** `ES` against `ZN`, and whether capital shelters in Treasuries or in Gold

CFTC data lags (Tuesday positions, published Friday), so each contract is scored with week-over-week flow, a 26-week COT Index and commercial hedger divergence, then run through four gates.

## How a contract is classified

Gates run in order and the first match wins. Thresholds are named parameters (see [Configuration](#configuration)).

| Gate | Labels | Meaning |
|---|---|---|
| 1 | BULLISH / BEARISH UNWIND | Speculators are at a range extreme and are now reversing. An active counter-trend play. |
| 2 | EXTREME LONG / SHORT | Crowded positioning with the flow still going the same way. No chase, fade watch. Flagged when commercial hedgers sit at the opposite extreme. |
| 3 | BULLISH / BEARISH TREND | Mid-range positioning with net and flow agreeing. An active trend play. |
| 4 | NEUTRAL | Everything else. |

The full rules are in [`docs/STRATEGY_SPEC.md`](docs/STRATEGY_SPEC.md).

## Macro regime

After the gates, a readout combines the contracts:

- **RISK-OFF / INSURANCE BID:** gold is Bullish, a safe haven (`JPY`, `CHF` or `ZN`) is Bullish, and equities are Bearish or crowded long.
- **GROWTH / REFLATION BID:** oil, equities, `AUD` and `CAD` are Bullish while `JPY` and `CHF` are Bearish.
- **MIXED:** neither rule is met.
- **FX cross matrix:** every Bullish currency lined up against every Bearish one. Commodities and bonds are never paired.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        S1["CFTC Socrata API"]
        S2["deacot yearly zip files"]
    end
    S1 --> F["fetcher.py<br/>cache and fallback"]
    S2 -. fallback .-> F
    F --> V["validator.py<br/>data-quality checks"]
    V --> E["engine.py<br/>metrics and 4 gates"]
    CFG["config/<br/>thresholds"] --> E
    E --> M["macro.py<br/>regime and FX pairs"]
    E --> DB[("storage.py<br/>SQLite ledger")]
    M --> DB
    DB --> R["reporter.py"]
    M --> R
    R --> OUT["reports/latest_matrix.md<br/>and .csv"]
    CLI["cli.py<br/>python -m src"] --> F
    GHA["GitHub Actions<br/>every Saturday"] --> CLI
```

## Quick start

```bash
git clone https://github.com/Keamogetswe-source/cot-decision-engine.git
cd cot-decision-engine
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

pytest                    # run the tests
python -m src --dry-run   # print this week's report, write nothing
python -m src             # run for real
```

| Option | What it does |
|---|---|
| `--refresh` | Ignore the local cache and fetch again |
| `--dry-run` | Print the report; write no files and no ledger |
| `--no-backfill` | Score only the latest week |
| `--strict` | Exit with code 4 if the validator finds errors |
| `--ledger PATH`, `--reports-dir PATH` | Override the output locations |

Exit codes: 0 ok, 1 no data, 2 configuration error, 3 a write was refused, 4 data-quality errors under `--strict`.

## Configuration

Gate thresholds live in [`config/thresholds.example.toml`](config/thresholds.example.toml) and are illustrative defaults. To use your own values, copy it to `config/thresholds.local.toml`. Git ignores that file and the engine reads it first when it exists.

Results made with any threshold file other than the shipped example are written to `reports/local/` and `data/ledger.local.db`, which git also ignores. The public folders refuse them.

## Data and reliability

- **Sources, in order:** a local cache (12 hours), the CFTC Socrata API, then the yearly `deacot` zip files.
- **Validation:** missing weeks, duplicates, bad or negative values, stale data, history shorter than 27 weeks, and zero-range windows. Errors block a contract from being scored; warnings go in the report.
- **Ledger:** SQLite with idempotent upserts, so re-running a week never duplicates rows. Each run also re-scores earlier weeks, so regime changes are visible from the first run.
- **Weekly workflow:** runs the tests, runs the pipeline, and commits the report and ledger only when there is new data.

## Repository layout

```
config/    thresholds.example.toml
data/      ledger.db (committed by the weekly workflow)
docs/      STRATEGY_SPEC.md, DECISIONS.md, MASTER_PROMPT.md
reports/   latest_matrix.md and .csv (generated weekly)
scripts/   publish_report.sh
src/       contracts, fetcher, validator, config, engine, macro, storage, reporter, cli
tests/     one test module per source module, plus edge cases
```

## Design decisions

Every choice that shaped the engine, with its reasoning and status, is in [`docs/DECISIONS.md`](docs/DECISIONS.md). A few examples: the 26-week window includes the current week, a flat window gives NEUTRAL instead of dividing by zero, and a contract with bad data gets no label instead of a guess.

## Limits and what could come next

- **Positioning is not prediction.** Labels describe how speculators are positioned. They are not price forecasts.
- **`ZN` uses Legacy data.** Treasury futures carry large offsetting positions, so the Legacy net may be a poor read of "bond buying". Using the TFF report for `ZN` is an open decision (D-014).
- **Report dates, not publication dates.** CFTC publishes about three days after the report date, and sometimes later, as in the 2025 shutdown backlog. The validator cannot see that.
- **Ideas:** net positions as a share of open interest, 52- and 156-week index windows alongside the 26-week one, weekly prices with a small backtest, and the TFF report for FX and equities.

## Disclaimer

Educational and research project. Not financial advice.
