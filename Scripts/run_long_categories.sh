#!/usr/bin/env bash
# Scrape every category in a supermarket's LONG list, one process per category.
#
#   Scripts/run_long_categories.sh [woolworths|coles]    (default: woolworths)
#
# Batches for different supermarkets may be running at once: each category waits
# its turn for a shared lock, so only one browser is ever open. The scheduled-run
# host doesn't have the memory for two.
set -euo pipefail

SUPERMARKET="${1:-woolworths}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
PYTHON_BIN="$REPO_ROOT/.venv/bin/python"
CATEGORY_LISTS="$REPO_ROOT/Data/category_lists/${SUPERMARKET}-category-lists.json"
LOCK_FILE="$REPO_ROOT/Data/.scrape.lock"
# Exit code of __main__.py when the site refused us (EXIT_BLOCKED in Code/main.py)
EXIT_BLOCKED=3

case "$SUPERMARKET" in
    woolworths | coles) ;;
    *)
        echo "[boxaroo] Unknown supermarket: $SUPERMARKET (use woolworths or coles)" >&2
        exit 2
        ;;
esac

if [[ ! -x "$PYTHON_BIN" ]]; then
    echo "[boxaroo] Python venv not found or not executable at: $PYTHON_BIN" >&2
    echo "[boxaroo] Create it with: python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt" >&2
    exit 1
fi

if [[ ! -f "$CATEGORY_LISTS" ]]; then
    echo "[boxaroo] Category list cache not found at: $CATEGORY_LISTS" >&2
    echo "[boxaroo] Build it with: $PYTHON_BIN \"$REPO_ROOT/__main__.py\" --supermarket $SUPERMARKET --list_size TESTING --refresh_category_lists --headless" >&2
    exit 1
fi

category_names="$(
    CATEGORY_LISTS_PATH="$CATEGORY_LISTS" "$PYTHON_BIN" - <<'PY'
import json
import os
import pathlib

path = pathlib.Path(os.environ["CATEGORY_LISTS_PATH"])
data = json.loads(path.read_text(encoding="utf-8"))
categories = data.get("long")
if not isinstance(categories, list):
    raise SystemExit("Expected JSON key 'long' to be a list of category names")
for name in categories:
    if isinstance(name, str) and name.strip():
        print(name.strip())
PY
)"
categories=()
while IFS= read -r name; do
    if [[ -n "$name" ]]; then
        categories+=("$name")
    fi
done <<<"$category_names"

if [[ ${#categories[@]} -eq 0 ]]; then
    echo "[boxaroo] No categories found in 'long' list in: $CATEGORY_LISTS" >&2
    exit 1
fi

if command -v flock >/dev/null; then
    one_at_a_time=(flock "$LOCK_FILE")
else
    echo "[boxaroo] flock not found: don't run another supermarket's batch at the same time" >&2
    one_at_a_time=(env)
fi

# A category that fails or only partly scrapes exits non-zero. Keep going so one
# bad category does not skip the rest, then report the failures at the end. The
# exception is a site that refuses us: the rest would only be refused as well.
failed_categories=()
for category in "${categories[@]}"; do
    echo "[boxaroo] Running ${SUPERMARKET} category: ${category}"
    status=0
    "${one_at_a_time[@]}" "$PYTHON_BIN" "$REPO_ROOT/__main__.py" \
        --supermarket "$SUPERMARKET" --category "$category" --headless </dev/null || status=$?
    if [[ $status -eq $EXIT_BLOCKED ]]; then
        echo "[boxaroo] ${SUPERMARKET} is blocking us; stopping at category: ${category}" >&2
        exit "$EXIT_BLOCKED"
    fi
    if [[ $status -ne 0 ]]; then
        echo "[boxaroo] Category did not finish cleanly: ${category}" >&2
        failed_categories+=("$category")
    fi
done

if [[ ${#failed_categories[@]} -gt 0 ]]; then
    echo "[boxaroo] Categories with failed or partial runs: ${failed_categories[*]}" >&2
    exit 1
fi
