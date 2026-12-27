"""Woolworths-specific browser work: selectors, tile reading and page counts.

Everything a browser session needs whatever the site (start-up, retries, driver
restarts, pagination) is in `Code/web_driver.py`.
"""

import os
import platform
import random
import re
import time
from typing import Any

from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium_stealth import stealth

from Code import diagnostics
from Code.web_driver import WebDriver
from Code.woolworths_product_tiles import (
    PRODUCT_GRID_TILE_SELECTOR,
    PRODUCT_TILE_SELECTOR,
)

NEXT_BUTTON_LOCATORS = (
    (By.CSS_SELECTOR, "a[rel='next']"),
    (By.CSS_SELECTOR, "a[aria-labelledby='next']"),
    (
        By.XPATH,
        "//a[normalize-space()='Next' or .//span[normalize-space()='Next']]",
    ),
    (By.CSS_SELECTOR, "a[class*='pagination-next']"),
    (By.CSS_SELECTOR, ".paging-next"),
)

# The "Page X of Y" indicator in the pagination bar. Only the indicator is read:
# the page-number links follow it, so the whole bar's text runs together
# ("Page 1 of 2781234...").
PAGINATION_INDICATOR_SELECTOR = 'nav[aria-label="Pagination"] [role="region"]'
PAGE_POSITION_PATTERN = re.compile(r"page\s*(\d+)\s*of\s*(\d+)", re.IGNORECASE)
# Reads the indicator's text by script, which works even while Selenium
# considers the bar not displayed.
PAGE_POSITION_SCRIPT = """
var indicator = document.querySelector(arguments[0]);
return indicator ? indicator.textContent : '';
"""

# Every link and image URL in a tile, shadow root included. Which of them holds
# the product id is for the supermarket's normaliser to decide.
TILE_URLS_SCRIPT = """
var root = arguments[0] && (arguments[0].shadowRoot || arguments[0]);
if (!root) { return []; }
var urls = [];
root.querySelectorAll('a[href], img[src]').forEach(function (node) {
    urls.push(node.getAttribute('href') || node.getAttribute('src') || '');
});
return urls;
"""


class WoolworthsWebDriver(WebDriver):
    """Reads Woolworths category pages from the rendered product tiles."""

    next_button_locators = NEXT_BUTTON_LOCATORS
    page_query_parameter = "pageNumber"
    product_tile_selector = PRODUCT_TILE_SELECTOR
    product_grid_tile_selector = PRODUCT_GRID_TILE_SELECTOR

    def _add_site_options(self, chrome_options: Options) -> None:
        # Anti-bot bypass arguments
        chrome_options.add_argument("--disable-blink-features=AutomationControlled")
        chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
        chrome_options.add_experimental_option("useAutomationExtension", False)

    def _prepare_driver(self) -> None:
        platform_name = os.getenv(
            "SELENIUM_STEALTH_PLATFORM", f"Linux {platform.machine()}"
        )

        # Apply selenium-stealth
        stealth(
            self.driver,
            languages=["en-US", "en"],
            vendor="Google Inc.",
            platform=platform_name,
            webgl_vendor="Intel Inc.",
            renderer="Intel Iris OpenGL Engine",
            fix_hairline=True,
        )

    def get_category_total_items(self) -> int | None:
        # Read visible total count from the page. Try a few common selectors, then fallback to counting tiles.
        script = r"""
        try {
            var selectors = [
                '[class*="pagination-info_component_pagination-info"]',
                '.ais-Stats-text',
                '.search-result-count',
                '.search-results-count',
                '.ais-SearchResults__status',
                '.paging-summary',
                '.results-count',
                '.search-title',
                '.search-title-count'
            ];
            for (var s of selectors) {
                var el = document.querySelector(s);
                if (el && el.textContent && el.textContent.trim().length > 0) {
                    return el.textContent.trim();
                }
            }
            var bodyText = (document.body && (document.body.innerText || document.body.textContent)) || '';
            var displayMatch = bodyText.match(/displaying\s+\d+\s*[–-]\s*(?:to\s*)?\d+\s+of\s+\d[\d,]*\s+products/i);
            if (displayMatch && displayMatch[0]) {
                return displayMatch[0].trim();
            }
            var rangeMatch = bodyText.match(/\b\d[\d,]*\s*[–-]\s*(?:to\s*)?\d[\d,]*\s+of\s+\d[\d,]*\s+products\b/i);
            if (rangeMatch && rangeMatch[0]) {
                return rangeMatch[0].trim();
            }
            var tiles = document.querySelectorAll(arguments[0]);
            if (!tiles.length) {
                tiles = document.querySelectorAll(arguments[1]);
            }
            if (tiles) {
                return 'product-tiles:' + tiles.length;
            }
            return '';
        } catch (e) {
            return '';
        }
        """
        raw_text = self.execute_script(
            script, PRODUCT_GRID_TILE_SELECTOR, PRODUCT_TILE_SELECTOR
        )
        if not raw_text or not raw_text.strip():
            return None

        if raw_text.startswith("product-tiles:"):
            try:
                return int(raw_text.split(":", 1)[1])
            except ValueError:
                return None

        total_match = re.search(r"\bof\s+(\d[\d,]*)\b", raw_text, re.IGNORECASE)
        if total_match:
            try:
                return int(total_match.group(1).replace(",", ""))
            except ValueError:
                return None

        matches = re.findall(r"\d[\d,]*", raw_text)
        if matches:
            try:
                return int(matches[-1].replace(",", ""))
            except ValueError:
                return None

        return None

    def _read_page_position(self) -> tuple[int, int] | None:
        """Return (current page, page count) from the pagination bar.

        None when the bar can't be read, so callers fall back to confirming
        the end with a reload.
        """
        try:
            text = self.driver.execute_script(
                PAGE_POSITION_SCRIPT, PAGINATION_INDICATOR_SELECTOR
            )
        except Exception as exc:
            self.logger.debug(
                "Could not read the pagination bar: "
                f"{type(exc).__name__}: {diagnostics.first_line(str(exc))}"
            )
            return None
        match = PAGE_POSITION_PATTERN.search(text if isinstance(text, str) else "")
        if not match:
            return None
        return int(match.group(1)), int(match.group(2))

    def _read_page(
        self, page_number: int
    ) -> tuple[list[Any], list[dict[str, Any]], int]:
        """Wait for, scroll and extract the tiles on the current page."""
        # Add delay before waiting for products
        time.sleep(random.uniform(1, 2))

        # Wait for the products to load (either tile markup, see woolworths_product_tiles)
        self._wait_until(
            EC.presence_of_element_located((By.CSS_SELECTOR, PRODUCT_TILE_SELECTOR)),
            timeout=15,
        )

        # A modal dialog locks scrolling, so close it before scrolling
        self._dismiss_dialogs()

        # Simulate scrolling to load more content
        self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight / 2)")
        time.sleep(random.uniform(1, 2))
        self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(random.uniform(1, 2))

        # Get all product tiles
        product_elements = self._find_product_tiles()
        product_payloads = []
        extraction_failures = 0
        for element in product_elements:
            try:
                product_payloads.append(
                    {
                        "text": self._extract_text_from_product_element(element),
                        "urls": self._extract_urls_from_product_element(element),
                    }
                )
            except TimeoutError:
                extraction_failures += 1
                self.reload_page()
            except Exception:
                extraction_failures += 1

        return product_elements, product_payloads, extraction_failures

    def _find_product_tiles(self) -> list[Any]:
        """Return the tiles in the product grid, leaving out the carousels.

        Falls back to every tile on the page if the grid can't be found, so a
        markup change costs some unrelated rows rather than the whole category.
        """
        grid_tiles = self.driver.find_elements(
            By.CSS_SELECTOR, PRODUCT_GRID_TILE_SELECTOR
        )
        if grid_tiles:
            return grid_tiles
        self.logger.warning(
            "Product grid not found; collecting every product tile on the page"
        )
        return self.driver.find_elements(By.CSS_SELECTOR, PRODUCT_TILE_SELECTOR)

    def _extract_text_from_product_element(self, element: Any) -> str:
        """Return plain product text from a Selenium tile element."""
        if element is None:
            return ""

        if isinstance(element, str):
            return element.strip()

        try:
            text = element.text or ""
        except TimeoutError:
            raise
        except Exception:
            text = ""

        if isinstance(text, str) and text.strip():
            return text.strip()

        # If direct text is empty, read it in the page: from the shadow root of a
        # legacy wc-product-tile, otherwise the rendered text of a v2 tile.
        shadow_script = """
        var element = arguments[0];
        if (!element) {
            return "";
        }
        if (element.shadowRoot) {
            var section = element.shadowRoot.querySelector("section > div");
            return section ? section.textContent.trim() : "";
        }
        return (element.innerText || "").trim();
        """
        try:
            text = self.driver.execute_script(shadow_script, element)
        except TimeoutError:
            raise
        except Exception:
            text = ""

        if text is None:
            return ""

        if isinstance(text, str):
            return text.strip()

        try:
            return str(text).strip()
        except Exception:
            return ""

    def _extract_urls_from_product_element(self, element: Any) -> list[str]:
        """Return the link and image URLs in a tile, or [] when there are none."""
        if element is None or isinstance(element, str):
            return []
        try:
            urls = self.driver.execute_script(TILE_URLS_SCRIPT, element)
        except Exception:
            return []
        if not isinstance(urls, list):
            return []
        return [url for url in urls if isinstance(url, str) and url]
