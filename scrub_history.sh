#!/usr/bin/env bash
# Replaces the numeric gate thresholds with named parameters in EVERY commit.
# Run from the repo root with your .venv active and git-filter-repo installed:
#   pip install git-filter-repo
#   bash ~/Downloads/scrub_history.sh
# It makes a full backup first and does NOT push anything.
set -euo pipefail

if [ ! -d .git ]; then
  echo "Run this from the repo root (the folder that contains .git)."
  exit 1
fi
ORIGIN_URL="$(git remote get-url origin 2>/dev/null || true)"
if ! printf '%s' "$ORIGIN_URL" | grep -q "cot-decision-engine"; then
  echo "origin does not point at cot-decision-engine. Stopping so nothing is rewritten in the wrong repo."
  exit 1
fi
if ! git filter-repo --version >/dev/null 2>&1; then
  echo "git-filter-repo is not installed. Activate your .venv and run:  pip install git-filter-repo"
  exit 1
fi
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "You have uncommitted changes. Commit or stash them first, then run this again."
  exit 1
fi

BACKUP="../$(basename "$PWD")-backup-$(date +%Y%m%d-%H%M%S)"
cp -r . "$BACKUP"
echo "Backup written to $BACKUP"

EXPR="$(mktemp)"
cat > "$EXPR" <<'DOC_EOF'
regex:Spec_COT_Index <= 25%?(?!\d)==>Spec_COT_Index <= UNWIND_LOW
regex:prior week `<= 15%?(?!\d)==>prior week `<= UNWIND_LOW_PRIOR
regex:Spec_COT_Index >= 75%?(?!\d)==>Spec_COT_Index >= UNWIND_HIGH
regex:prior week `>= 85%?(?!\d)==>prior week `>= UNWIND_HIGH_PRIOR
regex:Spec_COT_Index >= 90%?(?!\d)==>Spec_COT_Index >= EXTREME_HIGH
regex:Spec_COT_Index <= 10%?(?!\d)==>Spec_COT_Index <= EXTREME_LOW
regex:Comm_COT_Index <= 15%?(?!\d)==>Comm_COT_Index <= COMM_FLAG_LOW
regex:Comm_COT_Index >= 85%?(?!\d)==>Comm_COT_Index >= COMM_FLAG_HIGH
regex:(?<!\d)20%? <= Spec_COT_Index <= 80%?(?!\d)==>TREND_MIN <= Spec_COT_Index <= TREND_MAX
DOC_EOF

git filter-repo --force --replace-text "$EXPR"
rm -f "$EXPR"

# filter-repo removes the remote on purpose; put it back.
if ! git remote get-url origin >/dev/null 2>&1; then
  git remote add origin "$ORIGIN_URL"
fi

echo
echo "Checking every commit for leftover numbers..."
LEFTOVER='Spec_COT_Index (<=|>=) (25|75|90|10)(%|[^0-9])|Comm_COT_Index (<=|>=) (15|85)(%|[^0-9])|prior week `(<=|>=) (15|85)|(^|[^0-9])20%? <= Spec_COT_Index'
if git log --all -p | grep -Eq "$LEFTOVER"; then
  echo "FAILED: some real numbers are still in the history. Nothing was pushed."
  echo "Your backup is at $BACKUP"
  exit 1
fi
echo "Clean: no threshold numbers found in any commit."
echo
echo "Next:"
echo "  1. Make the GitHub repo private first (Settings > General > Danger Zone), if it is public."
echo "  2. git push --force origin main"
