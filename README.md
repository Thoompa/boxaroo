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

## Output

- Data files are saved into `Data/<YYYY-MM-DD>/woolworths-<YYYY-MM-DD>-<category>.csv` when run with `--category`, otherwise `...-<size>.csv`. Re-running on the same day appends to the same file
- Each CSV has a `<csv name>.status.json` beside it recording, per category, whether it finished `complete`, `partial` or `failed`, with rows written, pages read, the expected total and any error
- On a browser failure, a screenshot, the page HTML and diagnostics are saved to `Logs/failure-captures/<YYYY-MM-DD>/`
- CSV columns: `Product Name, Price, Unit Price, Promotion, SKU`. SKU is the Woolworths stockcode, a stable product id. CSVs from before it was added have no SKU column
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
