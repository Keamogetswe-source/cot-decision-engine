#!/usr/bin/env bash
# Commit and push the weekly report and ledger, but only when the report changed.
# Used by .github/workflows/weekly_cot.yml. The fetch time in the report header
# changes on every run, so it is ignored when deciding whether anything is new.
set -euo pipefail

REPORT_FILES=(reports/latest_matrix.md reports/latest_matrix.csv)
LEDGER=data/ledger.db
NORMALIZE='s/fetched [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2} UTC/fetched X UTC/'

for file in "${REPORT_FILES[@]}"; do
  if [ ! -f "$file" ]; then
    echo "Missing $file; nothing to publish."
    exit 1
  fi
done

# True when the file differs from the committed one, apart from the fetch time.
changed() {
  local file="$1"
  if ! git cat-file -e "HEAD:$file" 2>/dev/null; then
    return 0
  fi
  ! diff -q <(git show "HEAD:$file" | sed -E "$NORMALIZE") <(sed -E "$NORMALIZE" "$file") >/dev/null
}

new_data=false
for file in "${REPORT_FILES[@]}"; do
  if changed "$file"; then
    new_data=true
  fi
done

if [ "$new_data" = false ]; then
  echo "No new report data (only the fetch time differs). Nothing to commit."
  exit 0
fi

git add -- "${REPORT_FILES[@]}"
if [ -f "$LEDGER" ]; then
  git add -- "$LEDGER"
fi

DATE="$(grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}' reports/latest_matrix.md | head -1)"
git -c user.name="github-actions[bot]" \
    -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
    commit -m "chore(report): weekly COT report for ${DATE}"

BRANCH="${GITHUB_REF_NAME:-$(git rev-parse --abbrev-ref HEAD)}"
if ! git push origin "HEAD:${BRANCH}"; then
  git pull --rebase origin "${BRANCH}"
  git push origin "HEAD:${BRANCH}"
fi
echo "Published the report for ${DATE}."
