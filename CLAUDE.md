# Boxaroo

Selenium-based scraper that collects Woolworths and Coles (Australia) product and price data, one category at a time, into dated CSV files. Coles refuses unattended runs and only works when a person does its bot check in a visible browser (see `README.md`), so only Woolworths produces scheduled data. A Vue 3 front-end in `BoxarooApp/` is for viewing the data. The goal is a reliable, repeatable record of supermarket prices over time, so completeness and trustworthy run reporting matter more than raw speed.

## Layout

- `Code/` — scraper, with the code shared by every supermarket at the top level. `cli.py`/`main.py` entry, `scrape_coordinator.py` orchestrates runs, `web_driver.py` (shared Selenium start-up, retries, pagination, dialog closing), `category_source.py` and `category_data_normaliser.py` (shared category cache policy, and per-page save, dedupe and outcome), `file_handler.py`, `logger.py`, `diagnostics.py`/`failure_capture.py` (`Page stats:` lines and failure captures in `Logs/failure-captures/`).
- `Code/woolworths/` and `Code/coles/` — one folder per supermarket: `adapter.py`, and its own `web_driver.py`, `category_source.py` and `category_data_normaliser.py` subclassing the shared files of the same name. Woolworths also has `product_tiles.py` (selectors for both tile layouts) and `product_parser.py` (tile text); Coles has `config.py` (postcode).
- `Tests/` — pytest suite; shared test doubles live in `Tests/test_helpers.py`. `test_coles_saved_pages.py` scrapes pages rebuilt from real Coles data, from a local web server in headless Chrome. `test_dom_contract.py` runs the scraper's selectors in headless Chrome against saved Woolworths markup in `Tests/fixtures/dom/` (skipped if Chrome is unavailable); refresh those fixtures with `Scripts/capture_dom_fixtures.py` when the site's markup changes.
- `Scripts/run_long_categories.sh [woolworths|coles]` — runs each category as its own headless process, one browser at a time across both supermarkets (how scheduled runs work); `Deploy/` has example systemd units.
- `Config/performance.example.json` — per-device ETA tuning (`Config/performance.json` is git-ignored). `Config/coles.example.json` — Coles postcode, empty for the site's default location (`Config/coles.json` is git-ignored).
- `Data/` (CSV output, category list cache) and `Logs/` are git-ignored. `Logs/odyssey/` and `Data/odyssey/` hold logs and data copied from the scheduled-run host (Odyssey).

## Commands

- Setup: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt pytest`
- Tests: `python -m pytest -q` (live-site tests are marked `live` and skipped unless opted in)
- Live tests: `python -m pytest -m live`, or select the test by file/id, e.g. from the VS Code Testing panel (headless; `BOXAROO_LIVE_HEADED=1` for a visible browser; failures save a screenshot and HTML to `Logs/live-test-failures/`)
- Run one category: `python __main__.py --category <name> --headless` (add `--supermarket coles` for Coles)
- Quick check: `python __main__.py --list_size TESTING --logging_level DEBUG`
- Full usage and list sizes: `README.md`

## Conventions

- All imports at the top of the file, never inline.
- Tests use GIVEN/WHEN/THEN comments (WHEN in passive voice), `Dummy*` test doubles, and reuse `Tests/test_helpers.py` (`.github/instructions/python-tests.instructions.md`).
- `Code/web_driver.py` uses CRLF line endings; preserve them when editing.
- Formatting/linting via pre-commit (Black, Ruff).
- Commit messages: a heading, a summary paragraph, then dot points, all following the 50/72 rule (heading 50 characters or fewer, body lines wrapped at 72). Do not add a `Co-Authored-By` line.
- Scraping is slow (hours per large category) and the site bot-detects: don't add live scraping to routine verification.
- Site-specific code goes in the subclasses in `Code/woolworths/` and `Code/coles/`, not in the shared driver, category source or normaliser.
- The Coles driver currently doesn't disguise the browser, and a refusal (`SiteBlockedError`) ends the run with exit code 3 instead of being retried. A visible run first waits for a person to do Coles' bot check (Tim asked for this); the scraper must never do the check itself. Claude chose the rest when building it (27 Dec 2026); the owner hasn't confirmed it.
- Branch names: `<task type>/<task description>`, e.g. `fix/incremental-save-and-run-status`. When asked to create a branch, branch off `main`.

## Known issues

A review of ~5 months of run logs found data-collection problems (lost runs, truncated categories, parsing bugs, unreliable totals). They are tracked, with evidence and priorities, in [.claude/known-issues.md](.claude/known-issues.md). Read it before changing scraping, pagination, storage or run-summary code, and update it when an issue is fixed or a new one is found.
