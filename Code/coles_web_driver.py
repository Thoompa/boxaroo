"""Coles-specific browser work: reading the listing data and spotting a refusal.

Coles is a Next.js site. Every category page carries the data it was rendered
from as JSON in `<script id="__NEXT_DATA__">`, so one short script reads a whole
page of products. That replaces several browser calls per tile, which is what
makes a page slow on the scheduled-run host.

The browser is not disguised for Coles (no selenium-stealth, no hidden
automation flags). If Coles refuses it, the run stops and says so. Start-up,
retries, pagination and random pauses are shared, in `Code/web_driver.py`.
"""

import math
import random
import time
from typing import Any

from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

from Code.contracts import SiteBlockedError
from Code.web_driver import WebDriver

# How long to wait for a page's listing data (the scheduled-run host is slow).
LISTING_WAIT_SECONDS = 30

# True on the page Coles' bot protection (Imperva) serves instead of the site.
# Normal pages load Imperva scripts too, so the page data must also be missing.
BLOCKED_SCRIPT = """
if (document.getElementById('__NEXT_DATA__')) { return false; }
return Boolean(document.querySelector('iframe[src*="_Incapsula_Resource"]'))
    || /pardon our interruption/i.test(document.title);
"""

# The parts of the page data the scraper uses, or null when there is no listing.
# Only products are returned: the results also hold advertising tiles.
LISTING_SCRIPT = """
var node = document.getElementById('__NEXT_DATA__');
if (!node) { return null; }
var pageProps = ((JSON.parse(node.textContent).props || {}).pageProps) || {};
var search = pageProps.searchResults;
if (!search || !Array.isArray(search.results)) { return null; }
var trolley = (pageProps.initialState || {}).trolley || {};
var location = document.getElementById('delivery-selector-button');
return {
    page: search.start + 1,
    page_size: search.pageSize,
    total: search.noOfResults,
    store_id: trolley.storeId || '',
    location: location ? location.textContent.trim() : '',
    products: search.results.filter(function (result) {
        return result._type === 'PRODUCT';
    }).map(function (product) {
        var pricing = product.pricing || {};
        return {
            id: product.id,
            brand: product.brand,
            name: product.name,
            size: product.size,
            price: pricing.now,
            was_price: pricing.was,
            unit_price: pricing.comparable,
            save_statement: pricing.saveStatement,
            offer: pricing.offerDescription
        };
    })
};
"""


class ColesWebDriver(WebDriver):
    """Reads Coles category pages from the data embedded in them."""

    next_button_locators = ((By.CSS_SELECTOR, "a#pagination-button-next[href]"),)
    page_query_parameter = "page"
    product_tile_selector = '[data-testid="product-tile"]'
    product_grid_tile_selector = (
        '[data-testid="product-tiles"] [data-testid="product-tile"]'
    )
    # The store whose prices were last read, to notice if it changes mid-run.
    _store_id = ""

    def _add_site_options(self, chrome_options: Options) -> None:
        # The listing is in the HTML itself, so neither the images nor the
        # end of the page load are needed. Both cost memory and time.
        chrome_options.page_load_strategy = "eager"
        chrome_options.add_experimental_option(
            "prefs", {"profile.managed_default_content_settings.images": 2}
        )

    def _raise_if_blocked(self) -> None:
        if self.driver.execute_script(BLOCKED_SCRIPT) is not True:
            return
        blocked = SiteBlockedError(
            "Coles refused the page (Imperva bot protection), so nothing more "
            "was requested"
        )
        self._capture_failure(blocked, 0)
        raise blocked

    def _read_listing(self) -> dict[str, Any] | None:
        listing = self.driver.execute_script(LISTING_SCRIPT)
        return listing if isinstance(listing, dict) else None

    def get_category_total_items(self) -> int | None:
        listing = self._read_listing()
        total = listing.get("total") if listing else None
        return total if isinstance(total, int) else None

    def _read_page_position(self) -> tuple[int, int] | None:
        try:
            listing = self._read_listing()
        except Exception as exc:
            self.logger.debug(
                f"Could not read the page position: {type(exc).__name__}: {exc}"
            )
            return None
        if not listing or not listing.get("page_size"):
            return None
        return listing["page"], math.ceil(listing["total"] / listing["page_size"])

    def _read_page(
        self, page_number: int
    ) -> tuple[list[Any], list[dict[str, Any]], int]:
        """Wait for this page's listing data and return its products."""
        time.sleep(random.uniform(1, 2))

        def listing_for_this_page(_driver: Any) -> dict[str, Any] | bool:
            self._raise_if_blocked()
            listing = self._read_listing()
            # A slow navigation can leave the previous page in place for a
            # while; its products must not be stored as this page's.
            if listing is None or listing.get("page") != page_number:
                return False
            return listing

        listing = self._wait_until(listing_for_this_page, LISTING_WAIT_SECONDS)
        self._note_location(listing, page_number)
        products = listing["products"]
        return products, products, 0

    def _note_location(self, listing: dict[str, Any], page_number: int) -> None:
        """Log which store the prices are for, and warn if it changes.

        Coles prices depend on the location, so rows from two stores in one
        category would not be comparable.
        """
        store_id = str(listing.get("store_id") or "")
        if page_number == 1:
            self.logger.log(
                f"Coles prices are for store {store_id or 'unknown'}: "
                f"{listing.get('location') or 'location not shown'}"
            )
        elif store_id != self._store_id:
            self.logger.warning(
                f"Coles store changed from {self._store_id or 'unknown'} to "
                f"{store_id or 'unknown'} on page {page_number}"
            )
        self._store_id = store_id
