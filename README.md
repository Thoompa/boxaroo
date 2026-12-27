# Boxaroo

## Setup

1. Create a virtual environment (recommended):
  - macOS / Linux:
    - `python3 -m venv .venv`
    - `source .venv/bin/activate`
  - Windows PowerShell:
    - `python -m venv .venv`
    - `.\.venv\Scripts\Activate.ps1`
2. Install requirements:
  - `python -m pip install -r requirements.txt`

### Device-Specific Performance Config

Boxaroo supports per-device runtime tuning for list-size ETA output.

1. Copy the tracked template to your local config file:
  - macOS / Linux:
    - `cp Config/performance.example.json Config/performance.json`
  - Windows PowerShell:
    - `Copy-Item Config/performance.example.json Config/performance.json`
2. Edit `Config/performance.json` with values for your device.

Notes:
- `Config/performance.example.json` is tracked in git as the schema template.
- `Config/performance.json` is intentionally ignored and stays local to each device.
- When adding a new config key, update `Config/performance.example.json` and commit it.

### Linux Browser Prerequisites

Boxaroo requires a Chromium/Chrome browser binary and a matching `chromedriver` binary.
Install both before running on Linux:

- Debian / Ubuntu / Raspberry Pi OS:
  - `sudo apt install chromium chromium-driver`
- Arch / EndeavourOS:
  - `sudo pacman -S chromium chromedriver`
- Fedora:
  - `sudo dnf install chromium chromedriver`
- openSUSE:
  - `sudo zypper install chromium chromedriver`

Verify your binaries are discoverable:

```bash
which chromium || which google-chrome
which chromedriver
```

If binaries are installed in non-standard locations, set explicit paths:

```bash
export CHROME_BINARY=/path/to/chromium-or-chrome
export CHROMEDRIVER=/path/to/chromedriver
```

## Run

- DEBUG test run (tiny category sample):
  - `python __main__.py --list_size TESTING --logging_level DEBUG`
- Short run (~10 min):
  - `python __main__.py --list_size SHORT --logging_level INFO`
- Medium run (~35 min):
  - `python __main__.py --list_size MEDIUM --logging_level INFO`
- Long run (~2.5 hrs):
  - `python __main__.py --list_size LONG --logging_level INFO`
- Full run (~8 hrs):
  - `python __main__.py --list_size FULL --logging_level INFO`

### List sizes

| Size    | Products per category | Approximate runtime |
|---------|-----------------------|---------------------|
| TESTING | ≤ 3 categories        | ~2 min              |
| SHORT   | < 1 000               | ~12 min             |
| MEDIUM  | < 1 800               | ~35 min             |
| LONG    | < 10 000              | ~2.5 hrs            |
| FULL    | all categories        | ~8 hrs              |

Thresholds are based on the number of products in each Woolworths category.
Run `--help` to see dynamic ETA estimates calculated from cached product totals:

```
python __main__.py --help
```

### Refreshing category lists

Category lists and product totals are cached in `Data/category_lists/woolworths-category-lists.json`.
To rebuild the cache from the live website (required after site structure changes):

```
python __main__.py --list_size SHORT --refresh_category_lists
```

## Coles

Add `--supermarket coles` to any command (the default is Woolworths):

```bash
python __main__.py --supermarket coles --category bakery --headless
```

> **Status (27 Dec 2026): Coles refuses the scraper's browser.** Its bot protection (Imperva) blocked headless Chrome on the first request, and showed a visible Chrome window a CAPTCHA on its second page, so no live scrape has worked yet. Everything after that point is tested against pages rebuilt from real Coles data. The scripts that read a page were also checked on real Coles pages in an ordinary browser.

- **It doesn't disguise itself.** Unlike the Woolworths driver, the Coles driver doesn't use `selenium-stealth` or hide that the browser is automated. It keeps the random pauses and follows the site's Next link from page to page.
- **A visible run lets you do the bot check.** Without `--headless`, a refused page pauses the run with an `ACTION NEEDED` message. Do the check in the Chrome window and the run carries on in the same browser. It gives up after 10 minutes, or if you close the window. The scraper only waits; it never touches the check, and nothing is remembered for the next run. Coles may ask again, and whether it lets the run through after a check hasn't been confirmed.
- **A headless run stops when refused.** So does a visible one if the check isn't done. One refused page ends the run: no retries, no further categories. Rows already read are kept, a failure capture is saved, and the exit code is 3 (1 means a partial or failed run).
- **It reads the data in the page.** Each category page embeds its products as JSON, so a page is one script call instead of several per tile. Images aren't loaded in headless runs. Both are to suit a Raspberry Pi.
- **Categories.** The category list and its sizes come from a single page, cached in `Data/category_lists/coles-category-lists.json`. Tobacco and seasonal groupings such as "Bonus Credit Products" are left out. Some departments look like cross-cutting ranges (Lunchbox, Big Pack Value), so expect the same SKU in more than one file.
- **Location.** Prices depend on it. `Config/coles.example.json` has an empty `postcode`, which means the site's default (Melbourne 3000 when this was written); each run logs the store it got prices for. Choosing a location isn't built yet, so a postcode in `Config/coles.json` stops the run with an error instead of recording prices for the wrong place.

### Running both supermarkets on one host

`Scripts/run_long_categories.sh [woolworths|coles]` runs each category in its own process (Woolworths when no name is given). Batches can overlap: categories take turns through a lock (`flock`), so only one browser is open at a time. The script needs the category cache, so build it once first:

```bash
python __main__.py --supermarket coles --list_size TESTING --refresh_category_lists --headless
```

`Deploy/boxaroo-coles-categories.example.*` has systemd units for Saturday 8am. Don't enable the timer until that command works on the host.

## Output

- Data files are saved into `Data/<YYYY-MM-DD>/<supermarket>-<YYYY-MM-DD>-<category>.csv` when run with `--category`, otherwise `...-<size>.csv`. Re-running on the same day appends to the same file
- Each CSV has a `<csv name>.status.json` beside it recording, per category, whether it finished `complete`, `partial` or `failed`, with rows written, pages read, the expected total and any error
- On a browser failure, a screenshot, the page HTML and diagnostics are saved to `Logs/failure-captures/<YYYY-MM-DD>/`
- CSV columns: `Product Name, Price, Unit Price, Promotion, SKU`. SKU is the Woolworths stockcode or Coles product id, a stable id within that supermarket. CSVs from before it was added have no SKU column
- Logs are saved into `Logs/Log-<YYYY-MM-DD>.txt`

## Features

- Five list sizes (TESTING / SHORT / MEDIUM / LONG / FULL) let you balance speed vs. coverage.
- `--help` displays dynamic ETA estimates per list size, calculated from cached product totals.
- `--refresh_category_lists` fetches the current category structure from the website and rebuilds the cache, including per-category and per-list product totals.
- `get_category_total_items` reads displayed product count from the website then falls back to tile count.
- `get_products` now tracks per-page `tiles/scraped/incomplete` statistics.
- `get_products` callback contract is plain-data only: callback input is a list of tile payloads (`{"text": ..., "urls": [...]}`), never Selenium `WebElement` objects.
- `get_category_data` logs category totals and incomplete item details.
- Partial product rows are retained with missing fields recorded.

## Testing

### Quick Start
```bash
# Activate virtual environment (if not already active)
# macOS / Linux:
source .venv/bin/activate

# Windows PowerShell:
.\.venv\Scripts\Activate.ps1

# Run tests
python -m pytest -q
```

### Setup Requirements
Before running tests, ensure the virtual environment and dependencies are installed:
```bash
# macOS / Linux:
python3 -m venv .venv
source .venv/bin/activate

# Windows PowerShell:
python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt
```

### Test Files
- `Tests/test_woolworths.py` - Woolworths scraper unit tests
- `Tests/test_web_driver.py` - Web driver tests
- `Tests/test_coles_saved_pages.py` - scrapes pages rebuilt from real Coles data (`Tests/fixtures/coles/`) from a local web server in headless Chrome, including being refused
- `Tests/test_dom_contract.py` - runs the scraper's selectors in headless Chrome against saved Woolworths markup in `Tests/fixtures/dom/` (skipped if Chrome is unavailable). When the site changes, refresh the fixtures with `python Scripts/capture_dom_fixtures.py` and review the diff
- Live-site tests are marked `live` and skipped by default; run them with `python -m pytest -m live`

### Verbose Output
```bash
python -m pytest -v  # Show individual test results
python -m pytest -vv # Extra verbose with full output
```

## Clean

- `Data` and `__pycache__` are ignored by `.gitignore` and not tracked.

## Pre-commit Hooks

This repository uses [pre-commit](https://pre-commit.com/) to enforce code quality and formatting standards automatically before each commit.

### What pre-commit does

- Formats Python code with **Black**
- Lints and auto-fixes with **Ruff**
- Removes trailing whitespace
- Ensures files end with a newline
- Checks YAML file syntax

### How to use

1. Ensure your virtual environment is activated:
  ```bash
  # macOS / Linux:
  source .venv/bin/activate

  # Windows PowerShell:
  .\.venv\Scripts\Activate.ps1
  ```
2. Install pre-commit (if not already):
  ```bash
  python -m pip install pre-commit
  pre-commit install
  ```
3. Hooks run automatically on `git commit`. To run all hooks manually on all files:
  ```bash
  pre-commit run --all-files
  ```
4. If any hook fails, fix the reported issues and re-add the files before committing again.

## Agent & Automation Documentation

Agents and automated tools should consult the following files for comprehensive project guidance, test plans, and development automation:

- **Scripts/dev_setup.sh** — Automated environment setup script

These files provide:
- Environment and dependency setup instructions
- Test and run command reference
- Detailed test coverage and priorities
- Manual review and logging requirements
- Project structure and file responsibilities

Agents should always check these files before making changes, running tests, or performing code analysis.
