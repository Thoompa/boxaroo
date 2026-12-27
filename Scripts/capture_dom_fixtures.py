"""Refresh the real-markup fixtures used by Tests/test_dom_contract.py.

Loads the live Woolworths site and saves the browse menu, a category page's
product count, the first few tiles of its product grid and its pagination bar
as small HTML fragments in Tests/fixtures/dom/. Run it when the
site's markup changes, then look at the diff: that diff is the markup change.

    python Scripts/capture_dom_fixtures.py [--headed]
"""

import argparse
import sys
import time
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from Code.logger import ILogger  # noqa: E402
from Code.woolworths_product_tiles import (  # noqa: E402
    PRODUCT_GRID_SELECTOR,
    PRODUCT_TILE_SELECTOR,
)
from Code.woolworths_web_driver import WoolworthsWebDriver  # noqa: E402

FIXTURE_DIR = PROJECT_ROOT / "Tests" / "fixtures" / "dom"
BASE_URL = "https://www.woolworths.com.au"
SAMPLE_CATEGORY = "deli"

CAPTURE_MENU_SCRIPT = """
var link = document.querySelector('a[href^="/shop/browse/"]');
var menu = link && link.closest('[class*="browse-flyout"]');
return menu ? menu.outerHTML : '';
"""

CAPTURE_TOTAL_SCRIPT = """
var el = document.querySelector('[class*="pagination-info_component_pagination-info"]');
return el ? el.outerHTML : '';
"""

GRID_TILES_KEPT = 4

# A copy of the product grid cut down to its first few tiles, without scripts,
# styles, icons or ad slots, to keep the fixture small.
CAPTURE_GRID_SCRIPT = """
var grid = document.querySelector(arguments[0]);
if (!grid) { return ''; }
var copy = grid.cloneNode(true);
copy.querySelectorAll('script, style, svg, noscript, [class*="mbox"]').forEach(
    function (node) { node.remove(); }
);
var tiles = copy.querySelectorAll(arguments[1]);
for (var i = arguments[2]; i < tiles.length; i++) { tiles[i].remove(); }
return copy.outerHTML;
"""

# The pagination bar ("Page X of Y", page links, next link), without icons.
CAPTURE_PAGINATION_SCRIPT = """
var bar = document.querySelector('nav[aria-label="Pagination"]');
if (!bar) { return ''; }
var copy = bar.cloneNode(true);
copy.querySelectorAll('svg').forEach(function (node) { node.remove(); });
return copy.outerHTML;
"""


class QuietLogger(ILogger):
    def __init__(self, logging_level=None):
        self.logging_level = logging_level

    def debug(self, message): ...
    def log(self, message): ...
    def warning(self, message):
        print(f"WARNING: {message}")

    def error(self, message):
        print(f"ERROR: {message}")


def write_fixture(name: str, source_url: str, fragment: str) -> None:
    if not fragment:
        raise SystemExit(f"Nothing captured for {name}; the markup has changed again")
    FIXTURE_DIR.joinpath(name).write_text(
        f'<!doctype html>\n<meta charset="utf-8">\n'
        f"<!-- Captured {date.today()} from {source_url} by "
        f"Scripts/capture_dom_fixtures.py -->\n{fragment}\n",
        encoding="utf-8",
    )
    print(f"Wrote {name} ({len(fragment)} characters)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args()

    driver = WoolworthsWebDriver(logger=QuietLogger(), headless=not args.headed)
    try:
        driver.get_page(BASE_URL)
        driver.execute_script(
            "var b = document.querySelector('button[aria-label=\"Browse Products\"]');"
            "if (b) { b.click(); }"
        )
        time.sleep(3)
        write_fixture(
            "menu_current.html", BASE_URL, driver.execute_script(CAPTURE_MENU_SCRIPT)
        )

        category_url = f"{BASE_URL}/shop/browse/{SAMPLE_CATEGORY}"
        driver.get_page(category_url)
        write_fixture(
            "category_total_current.html",
            category_url,
            driver.execute_script(CAPTURE_TOTAL_SCRIPT),
        )
        write_fixture(
            "product_grid_current.html",
            category_url,
            driver.execute_script(
                CAPTURE_GRID_SCRIPT,
                PRODUCT_GRID_SELECTOR,
                PRODUCT_TILE_SELECTOR,
                GRID_TILES_KEPT,
            ),
        )
        write_fixture(
            "pagination_current.html",
            category_url,
            driver.execute_script(CAPTURE_PAGINATION_SCRIPT),
        )
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
