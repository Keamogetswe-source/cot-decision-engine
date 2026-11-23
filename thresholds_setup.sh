#!/usr/bin/env bash
# Adds example gate thresholds as a config file and documents them as parameters.
# Run from the repo root AFTER scrub_history.sh:  bash ~/Downloads/thresholds_setup.sh
set -euo pipefail

if [ ! -d .git ]; then
  echo "Run this from the repo root (the folder that contains .git)."
  exit 1
fi
if ! git remote get-url origin 2>/dev/null | grep -q "cot-decision-engine"; then
  echo "origin does not point at cot-decision-engine. Stopping so nothing lands in the wrong repo."
  exit 1
fi
if [ ! -f docs/STRATEGY_SPEC.md ] || [ ! -f docs/DECISIONS.md ]; then
  echo "docs/STRATEGY_SPEC.md or docs/DECISIONS.md is missing. Finish the earlier days first."
  exit 1
fi
if ! grep -q "UNWIND_LOW" docs/STRATEGY_SPEC.md; then
  echo "The spec still has the old numbers. Run scrub_history.sh first."
  exit 1
fi

mkdir -p config

# ------------------------------------------------------------------- CONFIG
cat > config/thresholds.example.toml <<'DOC_EOF'
# Illustrative gate thresholds on the 0-100 COT Index scale.
# To use your own values, copy this file to config/thresholds.local.toml.
# Git ignores that file, and the engine reads it first when it exists.

window_weeks = 26

[gates]
unwind_low = 30           # Gate 1, BULLISH UNWIND: index at or below this
unwind_low_prior = 20     # Gate 1, BULLISH UNWIND: prior-week index at or below this
unwind_high = 70          # Gate 1, BEARISH UNWIND: index at or above this
unwind_high_prior = 80    # Gate 1, BEARISH UNWIND: prior-week index at or above this
extreme_high = 95         # Gate 2, EXTREME LONG: index at or above this
extreme_low = 5           # Gate 2, EXTREME SHORT: index at or below this
comm_flag_low = 20        # Gate 2, EXTREME LONG flag: commercial index at or below this
comm_flag_high = 80       # Gate 2, EXTREME SHORT flag: commercial index at or above this
trend_min = 25            # Gate 3: index at or above this
trend_max = 75            # Gate 3: index at or below this
DOC_EOF

touch .gitignore
if ! grep -qx "config/thresholds.local.toml" .gitignore; then
  printf "config/thresholds.local.toml\n" >> .gitignore
fi

# --------------------------------------------------------------------- SPEC
python3 - <<'PY'
from pathlib import Path

path = Path("docs/STRATEGY_SPEC.md")
text = path.read_text()

text = text.replace(
    "and reflected below.",
    "and reflected below. Gate thresholds are named parameters, and the values shown are examples (D-010).",
    1,
)

block = """### Parameters

Gate thresholds are named parameters on the 0-100 COT Index scale. The values below are illustrative defaults from `config/thresholds.example.toml`; they can be overridden locally (D-010).

| Parameter | Example | Meaning |
|---|---|---|
| `UNWIND_LOW` | 30 | BULLISH UNWIND: index at or below this |
| `UNWIND_LOW_PRIOR` | 20 | BULLISH UNWIND: prior-week index at or below this |
| `UNWIND_HIGH` | 70 | BEARISH UNWIND: index at or above this |
| `UNWIND_HIGH_PRIOR` | 80 | BEARISH UNWIND: prior-week index at or above this |
| `EXTREME_HIGH` | 95 | EXTREME LONG: index at or above this |
| `EXTREME_LOW` | 5 | EXTREME SHORT: index at or below this |
| `COMM_FLAG_LOW` | 20 | EXTREME LONG flag: commercial index at or below this |
| `COMM_FLAG_HIGH` | 80 | EXTREME SHORT flag: commercial index at or above this |
| `TREND_MIN` | 25 | Trend gates: index at or above this |
| `TREND_MAX` | 75 | Trend gates: index at or below this |

"""
anchor = "## 6. Macro Regime Readout"
if "### Parameters" not in text and anchor in text:
    text = text.replace(anchor, block + anchor, 1)

path.write_text(text)
PY

# ---------------------------------------------------------------- DECISIONS
python3 - <<'PY'
from pathlib import Path

path = Path("docs/DECISIONS.md")
text = path.read_text()

row = "| D-010 | Gate thresholds are named parameters; the repository ships example values | Accepted |"
if "| D-010 |" not in text:
    lines = text.split("\n")
    last = max(i for i, line in enumerate(lines) if line.startswith("| D-"))
    lines.insert(last + 1, row)
    text = "\n".join(lines)

section = """## D-010: Thresholds are parameters

**Context:** The gates use numeric thresholds. Hard-coding them would make every tweak a code change and would bake one set of values into the project.

**Decision:** Gate thresholds are named parameters. The repository ships illustrative defaults in `config/thresholds.example.toml`. The engine reads `config/thresholds.local.toml` first when it exists, and git ignores that file. Documents refer to parameters by name and show example values only.

**Consequences:** The engine loads this config (Milestone 3, with `engine.py`), and tests run against the example file. Output from the shipped defaults is illustrative.
"""
if "## D-010" not in text:
    text = text.rstrip("\n") + "\n\n" + section

path.write_text(text)
PY

# ------------------------------------------------------------------- README
if [ -f README.md ]; then
python3 - <<'PY'
from pathlib import Path

path = Path("README.md")
text = path.read_text()
if "config/" not in text:
    text = text.replace(
        "src/       contracts",
        "config/    thresholds.example.toml (illustrative gate thresholds)\nsrc/       contracts",
        1,
    )
path.write_text(text)
PY
fi

echo
echo "Written: config/thresholds.example.toml, spec parameters table, D-010, .gitignore entry"
echo "Next: git add -A && review with git status, then commit and push."
