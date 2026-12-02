# Decision Log

Choices that shape the engine, with the reason and the current status. A rule changes here first, then in `STRATEGY_SPEC.md`.

| ID | Decision | Status |
|---|---|---|
| D-001 | The 26-week window includes the current week | Accepted |
| D-002 | Labels follow the index; a sign mismatch gets a note | Accepted |
| D-003 | A zero-range window gives NEUTRAL plus a data-quality warning | Accepted |
| D-004 | Overlay "Bullish" and "Bearish" include unwind and trend labels; Growth / Reflation needs both AUD and CAD | Accepted |
| D-005 | `engine.py` is built at the start of Milestone 3 | Accepted |
| D-006 | Python with `requests`, `pandas` and `pytest`; flat modules in `src/` | Accepted |
| D-007 | The weekly workflow commits the ledger back to the repository | Accepted |
| D-008 | The fetcher pulls 40 weeks of history by default | Accepted |
| D-009 | Zip fallback and a 12-hour local cache | Proposed |
| D-010 | Gate thresholds are named parameters; the repository ships example values | Accepted |
| D-011 | Validator reports only; errors block scoring, warnings go in the report | Proposed |
| D-012 | Engine behaviour for blocked contracts, zero values and history | Proposed |
| D-013 | Macro readout: three regimes, unlabelled contracts count as not met | Proposed |
| D-014 | Which report to use for ZN | Open |
| D-015 | SQLite ledger: three tables, upserts, public and private files | Proposed |
| D-016 | One command; reports and ledger share the public/private rule; weeks are back-filled | Proposed |
| D-017 | Weekly workflow: Saturday run, tests first, publish only when the report changed | Proposed |

---

## D-001: 26-week window

**Context:** The spec does not say whether the window includes the current week.

**Decision:** The window is the current week plus the 25 weeks before it. The prior-week index used by Gate 1 has its own window, ending the week before.

**Consequences:** Each contract needs at least 27 weeks of history for a full signal. The validator checks this in Milestone 2.

## D-002: Index versus sign

**Context:** The indices are relative to the 26-week range, so `EXTREME SHORT` can fire while `Spec_Net` is still positive, and `EXTREME LONG` while it is still negative.

**Decision:** The label follows the index, as written in the spec. When the sign of `Spec_Net` disagrees with the label, the engine records a sign-mismatch note.

**Consequences:** The report shows the note next to the label.

## D-003: Zero-range window

**Context:** If the 26-week high equals the low, the index formula divides by zero.

**Decision:** The index is undefined. The contract is labelled NEUTRAL with a data-quality warning.

**Consequences:** The validator detects zero-range windows (Milestone 2). The engine never divides by zero, and tests cover the case.

## D-004: Overlay wording

**Context:** The Macro Regime Readout uses "Bullish", "Bearish" and "Exhausted Long" without defining them. Growth / Reflation does not say whether one or both of AUD and CAD must be Bullish.

**Decision:**
- Bullish means BULLISH UNWIND or BULLISH TREND. Bearish means BEARISH UNWIND or BEARISH TREND.
- Exhausted Long means EXTREME LONG.
- Growth / Reflation needs both AUD and CAD Bullish.
- The FX Cross Matrix uses the same definition of active Bullish and Bearish.

**Consequences:** EXTREME labels and NEUTRAL never count as Bullish or Bearish.

## D-005: Where engine.py sits

**Context:** The four milestones in the master prompt do not mention `engine.py`.

**Decision:** The engine, with its tests, is built at the start of Milestone 3, before storage.

**Consequences:** The README roadmap reflects this.

## D-006: Tooling

**Context:** The master prompt asks for Python, `pytest` and a Socrata fetcher but names no libraries.

**Decision:** `requests` for the API, `pandas` for the rolling windows, `pytest` for tests. Modules live directly in `src/` and are imported as `src.<module>`. Tests are written alongside each module.

**Status:** Accepted at the start of Milestone 2.

## D-007: Ledger persistence on GitHub Actions

**Context:** A GitHub Actions runner starts from a clean filesystem every run, so the SQLite ledger has nowhere to live between weeks.

**Options:**
1. Commit the weekly `.db` file back to the repository.
2. Rebuild the ledger from cached CFTC data on every run.

**Status:** Accepted: option 1. It was chosen by default on Day 10, when no preference was given. The weekly workflow commits `data/ledger.db` along with the report, so the history keeps growing past the 40-week fetch window. Option 2 stays available as a fallback.

## D-008: Fetch window

**Context:** A full signal needs at least 27 weeks of history (D-001). Holiday delays or missing weeks can leave gaps.

**Decision:** The fetcher pulls 40 weeks of history by default, a buffer of 13 weeks. The window is a function parameter, not a strategy rule.

**Consequences:** The validator (Milestone 2) reports contracts that still have fewer than 27 usable weeks.

## D-009: Zip fallback and local cache (proposed)

**Context:** Milestone 2 asks for a `deacot{year}.zip` fallback and local `--refresh` caching.

**Proposal:**
- Socrata is tried first. If it fails or returns no rows, the yearly zip files on cftc.gov are used, one per calendar year in the window. If both fail, the run stops and reports both reasons.
- The cache is a CSV plus a small JSON file in `data/cache/`, which is git-ignored. It is reused for 12 hours, and only for a window and set of contracts it fully covers. `--refresh` skips it.
- A failed or empty fetch is never cached. A damaged cache counts as a miss, not an error.
- All of this lives in `fetcher.py`; no new module.

**Consequences:** The result records where the data came from ("socrata" or "zip") and any warnings, so the report can say when the fallback was used. The `--refresh` flag itself arrives with `cli.py` (Milestone 3).

**Status:** Proposed. The 12-hour limit is a guess; change it if you prefer something else.

## D-010: Thresholds are parameters

**Context:** The gates use numeric thresholds. Hard-coding them would make every tweak a code change and would bake one set of values into the project.

**Decision:** Gate thresholds are named parameters. The repository ships illustrative defaults in `config/thresholds.example.toml`. The engine reads `config/thresholds.local.toml` first when it exists, and git ignores that file. Documents refer to parameters by name and show example values only.

**Consequences:** The engine loads this config (Milestone 3, with `engine.py`), and tests run against the example file. Output from the shipped defaults is illustrative.

## D-011: Validator severities (proposed)

**Context:** Milestone 2 asks for checks on missing weeks, holiday delays and zero-range windows.

**Proposal:**
- The validator only reports. It never drops, repairs or fills data.
- **Errors** block a contract from being scored: no rows, duplicate weeks, missing or non-numeric positions or a missing week inside the scoring window, negative positions, fewer than 27 usable weeks (D-001), or a latest date that differs from the other contracts.
- **Warnings** go in the report: gaps or missing values older than the scoring window, irregular spacing, stale data, and zero-range windows. The engine labels a zero-range contract NEUTRAL (D-003).
- A report dated off a Tuesday is only a note. Holiday weeks shift dates, and the gap check catches real missing weeks.
- Windows count reports, not calendar weeks.

**Consequences:** The validator sees report dates, not publication dates, so it cannot see a late release such as the 2025 shutdown backlog. Tracking publication dates would be a separate change.

**Status:** Proposed.

## D-012: Engine behaviour (proposed)

**Context:** The spec leaves a few cases open: contracts the validator blocks, a net or flow of exactly zero, and where the thresholds are loaded.

**Proposal:**
- The engine is pure computation: positions and thresholds in, signals out. No network, files or database. Loading the thresholds lives in `config.py`.
- Gates are checked in order and the first match wins. A net or flow of exactly zero never counts as a trend (the spec says `> 0` and `< 0`). Gate 2 treats zero flow as in range (`>=` and `<=`).
- A contract the validator blocks, or one without enough history, gets no label. It is left out of the macro regime and the report shows why.
- If the prior-week index is undefined, Gate 1's prior-week clause is not applied. The contract can still be labelled on its current index.
- Each week is scored from its own trailing window, so past weeks can be re-scored from the same data.
- On Python 3.10, TOML is read through the `tomli` package.

**Consequences:** The weekly ledger (Day 8) can store signals computed here without recomputing history. The report needs a line for contracts that have no label.

**Status:** Proposed.

## D-013: Macro readout (proposed)

**Context:** Spec section 6 defines the Risk-Off and Growth rules and the FX cross matrix. It does not say what to call a week where neither rule is met, or how to treat contracts without a label.

**Proposal:**
- The readout has three values: RISK-OFF / INSURANCE BID, GROWTH / REFLATION BID, and MIXED when neither rule is met. MIXED is needed so the ledger can record regime transitions.
- Bullish and Bearish follow D-004. A contract with no label counts as not met in every rule, and the readout lists it.
- The two regimes cannot both be true in one week, because they need different `ES` labels.
- `ZN` is read as given: net long is Bullish ("bond buying"). When Risk-Off rests on `ZN` alone, the readout says so (D-014).
- The FX cross matrix lists every Bullish currency against every Bearish currency (long the Bullish one, short the Bearish one), in contract order and unranked. It uses currencies only.
- This lives in `macro.py`, separate from the gates in `engine.py`.

**Consequences:** The ledger (Day 8) stores one regime per report date and can compare it with the previous week's.

**Status:** Proposed.

## D-014: Which report to use for ZN (open)

**Context:** Treasury futures can carry large offsetting positions from different trader types, so the Legacy non-commercial net may be a poor read of "bond buying". Dashboards that cover Treasuries often use the asset-manager net from the Traders in Financial Futures (TFF) report instead.

**Options:**
1. Keep Legacy for `ZN`, as in the master prompt (current behaviour).
2. Add the TFF report for `ZN` only.

**Status:** Open. Until it is decided, Legacy is used and the readout carries a caveat when `ZN` alone supports Risk-Off.

## D-015: SQLite ledger (proposed)

**Context:** Milestone 3 asks for idempotent SQLite persistence in `cot_snapshots` and `weekly_signals`, plus `Prev Regime -> Current Regime` tracking.

**Proposal:**
- Three tables: `cot_snapshots` (raw weekly positions and where they came from), `weekly_signals` (one row per contract per week) and `weekly_regimes` (one row per week). The third table is an addition to the two named in the master prompt; it is what the transitions are read from.
- Every write is an upsert keyed on report date and contract (regimes: report date). Re-running a week updates its rows and never duplicates them. A week is written in a single transaction, so a failure keeps nothing.
- Transitions are read by comparing each stored week with the one before it, not stored a second time.
- Results made with the shipped example thresholds go to `data/ledger.db`. Results made with any other threshold file go to `data/ledger.local.db`, which git ignores. The public ledger refuses results from any other thresholds, so they cannot be written there by mistake.
- Whether `data/ledger.db` is committed to the repository is a separate question (D-007).

**Consequences:** The weekly report (Day 9) can show last week's regime and which contracts changed label by reading the ledger.

**Status:** Proposed.

## D-016: Command line and reports (proposed)

**Context:** Milestones 2 and 3 ask for a `--refresh` option, Markdown and CSV reports, and regime transitions.

**Proposal:**
- One command, `python -m src`, runs the whole pipeline: fetch, validate, score, regime readout, ledger, report.
- It writes `latest_matrix.md` and `latest_matrix.csv`. Results made with the shipped example thresholds go to `reports/`. Results made with any other threshold file go to `reports/local/`, which git ignores. The public folder refuses them, as the public ledger does (D-015), and the command checks this before it fetches anything.
- The report shows which threshold file was used but never the threshold values.
- Each run also re-scores every earlier week that has a full window, from the same data, so a previous regime exists from the first run. A contract the validator blocked stays unscored in all of those weeks.
- `--refresh` skips the cache (D-009). `--dry-run` prints the report and writes nothing, using a temporary ledger. `--strict` exits with code 4 if the validator found errors.
- Exit codes: 0 ok, 1 no data, 2 configuration error, 3 a write was refused, 4 data-quality errors under `--strict`.

**Consequences:** The Saturday workflow (Day 10) is a single `python -m src` step. Reports written from the example thresholds are safe to commit.

**Status:** Proposed.

## D-017: Weekly workflow (proposed)

**Context:** Milestone 4 asks for a Saturday GitHub Actions workflow, and D-007 asked where the ledger lives between runs.

**Proposal:**
- The workflow runs on Saturdays at 06:00 UTC, after CFTC's Friday release, and can also be started by hand. It uses only the shipped example thresholds and fails if a local threshold file is in the repository.
- It runs the tests first, then `python -m src --refresh --strict`.
- `scripts/publish_report.sh` commits `reports/latest_matrix.md`, `reports/latest_matrix.csv` and `data/ledger.db` as `github-actions[bot]`, but only when the report differs once the fetch time is ignored. A holiday-delayed release therefore produces no commit.
- If the validator finds errors, the report is still published and the run then fails, so the problem is visible.
- A separate `tests.yml` workflow runs the tests on Python 3.10 and 3.12 for every push and pull request, with coverage.

**Consequences:** The bot pushes to `main`, so pull before pushing your own work. The ledger is a binary file in git and its diffs are not readable; the history of the report is.

**Status:** Proposed.
