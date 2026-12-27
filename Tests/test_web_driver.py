import pytest
from selenium.common.exceptions import TimeoutException, WebDriverException
from Code.woolworths_web_driver import WoolworthsWebDriver
import Code.web_driver as web_driver_module
from Tests.test_helpers import (
    DummyCloseButton,
    DummyDialog,
    DummyWebDriverHarness,
    DummyWait,
    DummySeleniumSession,
    DummyUrlSession,
    DummyProductElement,
    DummyLogger,
    DummyDriverFactory,
)

# ============================================================
# WebDriver setup – browser/driver discovery
# ============================================================


def test_resolve_driver_binaries_prefers_env_paths(monkeypatch):
    # GIVEN: both executable environment variables point to valid binaries
    env_map = {
        "CHROME_BINARY": "/opt/browser/chrome",
        "CHROMEDRIVER": "/opt/driver/chromedriver",
    }
    monkeypatch.setattr(web_driver_module.os, "getenv", lambda key: env_map.get(key))
    monkeypatch.setattr(web_driver_module.os.path, "isfile", lambda path: True)
    monkeypatch.setattr(web_driver_module.os, "access", lambda path, mode: True)
    monkeypatch.setattr(web_driver_module.shutil, "which", lambda name: None)

    # WHEN: driver binaries are resolved
    browser_binary, chromedriver_binary = WoolworthsWebDriver._resolve_driver_binaries()

    # THEN: environment values are used for both binaries
    assert browser_binary == "/opt/browser/chrome"
    assert chromedriver_binary == "/opt/driver/chromedriver"


def test_resolve_driver_binaries_falls_back_to_path_search(monkeypatch):
    # GIVEN: environment overrides are absent but PATH contains Chrome and chromedriver
    monkeypatch.setattr(web_driver_module.os, "getenv", lambda key: None)
    monkeypatch.setattr(web_driver_module.os.path, "isfile", lambda path: False)
    monkeypatch.setattr(web_driver_module.os, "access", lambda path, mode: False)

    def resolve_from_path(name):
        mapping = {
            "chromium": None,
            "chromium-browser": None,
            "google-chrome": "/usr/bin/google-chrome",
            "google-chrome-stable": None,
            "chromedriver": "/usr/bin/chromedriver",
        }
        return mapping.get(name)

    monkeypatch.setattr(web_driver_module.shutil, "which", resolve_from_path)

    # WHEN: driver binaries are resolved
    browser_binary, chromedriver_binary = WoolworthsWebDriver._resolve_driver_binaries()

    # THEN: resolved PATH binaries are returned
    assert browser_binary == "/usr/bin/google-chrome"
    assert chromedriver_binary == "/usr/bin/chromedriver"


def test_resolve_driver_binaries_raises_with_linux_setup_guidance(monkeypatch):
    # GIVEN: neither browser nor chromedriver can be discovered
    monkeypatch.setattr(web_driver_module.os, "getenv", lambda key: None)
    monkeypatch.setattr(web_driver_module.os.path, "isfile", lambda path: False)
    monkeypatch.setattr(web_driver_module.os, "access", lambda path, mode: False)
    monkeypatch.setattr(web_driver_module.shutil, "which", lambda name: None)

    # WHEN: driver binary resolution is attempted
    # THEN: a setup error is raised with install guidance and override hints
    with pytest.raises(RuntimeError) as exc_info:
        WoolworthsWebDriver._resolve_driver_binaries()

    message = str(exc_info.value)
    assert "sudo apt install chromium chromium-driver" in message
    assert "sudo pacman -S chromium chromedriver" in message
    assert "CHROME_BINARY" in message
    assert "CHROMEDRIVER" in message


# ============================================================
# get_category_total_items – parsing product counts from page content
# ============================================================


def test_get_category_total_items_from_selector():
    # GIVEN: the script response contains a plain product count
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = "Showing 480 products"

    # WHEN: the category total is retrieved
    total = driver.get_category_total_items()

    # THEN: the numeric total is parsed correctly
    assert total == 480


def test_get_category_total_items_fallback_to_tile_count():
    # GIVEN: the product count is only available from tile elements on the page
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = "product-tiles:42"

    # WHEN: the category total is retrieved
    total = driver.get_category_total_items()

    # THEN: the correct product count is still returned
    assert total == 42


def test_get_category_total_items_parses_total_from_range_text():
    # GIVEN: the page displays the product count as a pagination range
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = "1 - 36 of 10,000 Products"

    # WHEN: the category total is retrieved
    total = driver.get_category_total_items()

    # THEN: the total product count is returned correctly
    assert total == 10000


def test_get_category_total_items_parses_total_from_updated_pagination_component():
    # GIVEN: the page displays the new pagination component text format
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = "1 –to 36 of 557 Products"

    # WHEN: the category total is retrieved
    total = driver.get_category_total_items()

    # THEN: the total product count is returned correctly
    assert total == 557


def test_get_category_total_items_parses_total_from_last_numeric_token():
    # GIVEN: the page shows a count string with no "of N" pattern
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = "Items 1,200"

    # WHEN: the category total is retrieved
    total = driver.get_category_total_items()

    # THEN: the last numeric token is parsed and returned
    assert total == 1200


def test_get_category_total_items_script_includes_pagination_info_selector():
    # GIVEN: the page exposes the total count via the new pagination component class
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = "Showing 1 Products"

    # WHEN: the category total is retrieved
    driver.get_category_total_items()

    # THEN: the extraction script targets the new pagination component class
    assert any(
        "pagination-info_component_pagination-info" in script
        for script in driver.scripts
    )


# ============================================================
# get_category_total_items – handling missing or unrecognisable counts
# ============================================================


def test_get_category_total_items_returns_none_for_empty_text():
    # GIVEN: the page provides no product count text
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = ""

    # WHEN: the category total is retrieved
    total = driver.get_category_total_items()

    # THEN: None is returned
    assert total is None


def test_get_category_total_items_returns_none_for_non_numeric_text():
    # GIVEN: the page shows text that contains no recognisable product count
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = "No products found"

    # WHEN: the category total is retrieved
    total = driver.get_category_total_items()

    # THEN: None is returned
    assert total is None


def test_get_category_total_items_returns_none_when_script_returns_none():
    # GIVEN: the product count element is absent from the page
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = None

    # WHEN: the category total is retrieved
    total = driver.get_category_total_items()

    # THEN: None is returned
    assert total is None


def test_get_category_total_items_returns_none_for_malformed_tile_count():
    # GIVEN: the tile-count fallback value is not a valid integer
    driver = DummyWebDriverHarness()
    driver._category_total_script_response = "product-tiles:abc"

    # WHEN: the category total is retrieved
    total = driver.get_category_total_items()

    # THEN: None is returned
    assert total is None


# ============================================================
# get_products – pagination and aggregation
# ============================================================


def test_get_products_page_stats_aggregation(monkeypatch):
    # GIVEN: a two-page category where only the first page reports an incomplete item
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(mark_incomplete_a=True)

    # WHEN: the products are retrieved
    res = WoolworthsWebDriver.get_products(driver, driver.driver.get_products_callback)

    # THEN: the scrape summary correctly reports the page number, total scraped, and incomplete count
    assert isinstance(res, dict)
    assert res["page_stats"][0]["page"] == 1
    assert res["page_stats"][0]["scraped"] == 2
    assert res["page_stats"][0]["incomplete"] == 1


def test_get_products_advances_using_next_href(monkeypatch):
    # GIVEN: a category with products spread across two pages
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()

    # WHEN: the products are retrieved across both pages
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [],
        },
    )

    # THEN: products from both pages are combined and page_stats has two entries
    assert result["products"] == ["A", "B", "C", "D"]
    assert len(result["page_stats"]) == 2
    assert result["page_stats"][1]["page"] == 2


def test_advance_to_next_page_uses_click_when_href_is_empty(monkeypatch):
    # GIVEN: the next pagination button has no href, requiring a JS click
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        next_button_href="", click_advances_url_to="page-2"
    )

    # WHEN: the next page is advanced
    result = WoolworthsWebDriver._advance_to_next_page(driver)

    # THEN: click-based navigation succeeds and True is returned
    assert result is True
    assert driver.driver.current_url == "page-2"


def test_advance_to_next_page_prefers_rel_next_selector(monkeypatch):
    # GIVEN: the current site exposes the next button via a semantic rel attribute
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        next_button_selectors={("css selector", "a[rel='next']")}
    )

    # WHEN: the next page is advanced
    result = WoolworthsWebDriver._advance_to_next_page(driver)

    # THEN: href-based navigation succeeds without the legacy class selector
    assert result is True
    assert driver.driver.current_url == "page-2"


def test_get_next_page_url_uses_legacy_selector_as_fallback():
    # GIVEN: only the legacy pagination selector is available on the page
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        next_button_selectors={("css selector", ".paging-next")}
    )

    # WHEN: the next page URL is retrieved
    result = WoolworthsWebDriver._get_next_page_url(driver)

    # THEN: the legacy selector still resolves the next page href
    assert result == "page-2"


def test_advance_to_next_page_returns_false_when_button_is_hidden(monkeypatch):
    # GIVEN: the next button exists but is not visible on the page
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(next_button_displayed=False)

    # WHEN: the next page is advanced
    result = WoolworthsWebDriver._advance_to_next_page(driver)

    # THEN: False is returned and no navigation occurs
    assert result is False


def test_advance_to_next_page_returns_false_when_button_is_missing(monkeypatch):
    # GIVEN: there is no next pagination button on the page
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(next_button_missing=True)

    # WHEN: the next page is advanced
    result = WoolworthsWebDriver._advance_to_next_page(driver)

    # THEN: False is returned and no navigation occurs
    assert result is False


# ============================================================
# get_products – result structure contract
# ============================================================


def test_get_products_payload_always_contains_required_keys(monkeypatch):
    # GIVEN: a standard two-page product listing
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [{"name": "A", "missing": ["unit_price"]}],
        },
    )

    # THEN: the result always contains the three required top-level keys
    assert "products" in result
    assert "incomplete_items" in result
    assert "page_stats" in result


def test_get_products_page_stats_track_incomplete_count(monkeypatch):
    # GIVEN: a callback that always reports one incomplete item per page
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()

    # WHEN: products are retrieved across two pages
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [{"name": elements[0], "missing": ["price"]}],
        },
    )

    # THEN: each page's stats record one incomplete item
    assert len(result["page_stats"]) == 2
    assert result["page_stats"][0]["incomplete"] == 1
    assert result["page_stats"][1]["incomplete"] == 1


def test_get_products_callback_receives_text_and_url_payloads(monkeypatch):
    # GIVEN: a two-page category and a callback that records what it receives
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()
    seen_payloads = []

    def callback(tiles, *, page_number):
        seen_payloads.extend(tiles)
        return {"products": [tile["text"] for tile in tiles], "incomplete_items": []}

    # WHEN: the products are retrieved
    WoolworthsWebDriver.get_products(driver, callback)

    # THEN: the callback received a text and URLs payload for every product
    assert [payload["text"] for payload in seen_payloads] == ["A", "B", "C", "D"]
    assert all(payload["urls"] == [] for payload in seen_payloads)


def test_get_products_leaves_out_carousel_tiles(monkeypatch):
    # GIVEN: pages whose product grid sits beside a "Most Popular" carousel
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(carousel_tiles=["POPULAR 1", "POPULAR 2"])
    seen_texts = []

    def callback(tiles, *, page_number):
        seen_texts.extend(tile["text"] for tile in tiles)
        return {"products": seen_texts[-len(tiles) :], "incomplete_items": []}

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, callback)

    # THEN: only the grid tiles reach the callback and are counted as page tiles
    assert seen_texts == ["A", "B", "C", "D"]
    assert [stat["product_tiles"] for stat in result["page_stats"]] == [2, 2]
    assert not [level for level, _ in driver.logger.records if level == "WARNING"]


def test_get_products_falls_back_to_all_tiles_without_a_product_grid(monkeypatch):
    # GIVEN: pages where the product grid markup can no longer be found
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        carousel_tiles=["POPULAR 1"], product_grid_missing=True
    )
    seen_texts = []

    def callback(tiles, *, page_number):
        seen_texts.extend(tile["text"] for tile in tiles)
        return {"products": [], "incomplete_items": []}

    # WHEN: the products are retrieved
    WoolworthsWebDriver.get_products(driver, callback)

    # THEN: every tile is still collected and each page warns about the missing grid
    assert seen_texts == ["A", "B", "POPULAR 1", "C", "D", "POPULAR 1"]
    warnings = [
        message for level, message in driver.logger.records if level == "WARNING"
    ]
    assert (
        warnings
        == ["Product grid not found; collecting every product tile on the page"] * 2
    )


def test_get_products_supports_list_return_from_callback(monkeypatch):
    # GIVEN: a callback that returns a plain list instead of a dict
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: [tile["text"] for tile in elements],
    )

    # THEN: all products are still aggregated correctly
    assert result["products"] == ["A", "B", "C", "D"]
    assert result["incomplete_items"] == []
    assert len(result["page_stats"]) == 2


def test_get_products_without_callback_returns_empty_products(monkeypatch):
    # GIVEN: no callback is provided
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver)

    # THEN: products and incomplete_items are empty; page_stats still records tile counts
    assert result["products"] == []
    assert result["incomplete_items"] == []
    assert len(result["page_stats"]) == 2
    assert result["page_stats"][0]["product_tiles"] == 2
    assert result["page_stats"][0]["scraped"] == 0


# ============================================================
# get_products – resilience and error handling
# ============================================================


def test_get_products_reloads_page_on_per_element_timeout(monkeypatch):
    # GIVEN: an element on the first page that times out during text extraction
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()
    reload_calls = []
    driver.reload_page = lambda: reload_calls.append(1)
    call_count = {"n": 0}

    def patched_extract(element):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise TimeoutError("element stale")
        return str(element)

    driver._extract_text_from_product_element = patched_extract

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda texts, *, page_number: {
            "products": [tile["text"] for tile in texts],
            "incomplete_items": [],
        },
    )

    # THEN: the page is reloaded for the timeout (plus once to confirm the end of
    # pagination); the failed element is skipped and tracked in stats
    assert len(reload_calls) == 2
    assert result["products"] == ["B", "C", "D"]
    assert len(result["page_stats"]) == 2
    assert result["page_stats"][0]["product_tiles"] == 2
    assert result["page_stats"][0]["extraction_failures"] == 1
    assert result["page_stats"][0]["scraped"] == 1
    assert result["page_stats"][1]["product_tiles"] == 2
    assert result["page_stats"][1]["extraction_failures"] == 0
    assert result["page_stats"][1]["scraped"] == 2


def test_get_products_records_failure_without_reload_on_generic_error(monkeypatch):
    # GIVEN: an element that raises a generic error during text extraction
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()
    reload_calls = []
    driver.reload_page = lambda: reload_calls.append(1)
    call_count = {"n": 0}

    def patched_extract(element):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise ValueError("parse failed")
        return str(element)

    driver._extract_text_from_product_element = patched_extract

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda texts, *, page_number: {
            "products": [tile["text"] for tile in texts],
            "incomplete_items": [],
        },
    )

    # THEN: the only reload is the end-of-pagination confirmation; the failure is
    # counted and remaining elements are scraped
    assert len(reload_calls) == 1
    assert result["page_stats"][0]["extraction_failures"] == 1
    assert result["page_stats"][0]["scraped"] == 1
    assert result["products"] == ["B", "C", "D"]


def test_get_products_does_not_mask_callback_typeerror(monkeypatch):
    # GIVEN: a callback that accepts page_number and raises an internal TypeError
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()

    def callback_with_page_context(elements, *, page_number):
        raise TypeError("internal callback type error")

    # WHEN: products are retrieved with the callback
    # THEN: the internal callback TypeError is propagated as-is
    with pytest.raises(TypeError, match="internal callback type error"):
        WoolworthsWebDriver.get_products(driver, callback_with_page_context)


# ============================================================
# get_products – hard driver reset behavior
# ============================================================


def test_get_products_triggers_driver_reset_after_threshold(monkeypatch):
    # GIVEN: a three-page category and a one-page reset threshold
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    logger = DummyLogger()
    driver = DummyWebDriverHarness()
    original_driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"], ["E", "F"]],
        page_urls=["page-1", "page-2", "page-3"],
    )
    driver.driver = original_driver
    driver.logger = logger
    driver.hard_driver_reset = True
    driver.max_pages_per_session = 1
    factory = DummyDriverFactory(
        pages=[["A", "B"], ["C", "D"], ["E", "F"]],
        page_urls=["page-1", "page-2", "page-3"],
    )
    driver._create_fresh_driver = factory

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [],
        },
        category_name="beauty",
    )

    # THEN: scraping resumes across driver resets without losing data
    assert result["products"] == ["A", "B", "C", "D", "E", "F"]
    assert len(result["page_stats"]) == 3
    assert original_driver.called.count(("quit",)) == 1
    assert factory.calls == 2
    assert factory.created_drivers[0].called == [("get", "page-2")]
    assert factory.created_drivers[1].called == [("get", "page-3")]
    assert any(
        level == "INFO" and "Driver reset triggered: pages_processed=1" in message
        for level, message in logger.records
    )
    assert any(
        level == "INFO" and "WebDriver reset completed:" in message
        for level, message in logger.records
    )


def test_get_products_does_not_reset_when_category_finishes_before_threshold(
    monkeypatch,
):
    # GIVEN: a single-page category and a higher reset threshold
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    logger = DummyLogger()
    driver = DummyWebDriverHarness()
    original_driver = DummySeleniumSession(pages=[["A", "B"]], page_urls=["page-1"])
    driver.driver = original_driver
    driver.logger = logger
    driver.hard_driver_reset = True
    driver.max_pages_per_session = 12
    factory = DummyDriverFactory(pages=[["A", "B"]], page_urls=["page-1"])
    driver._create_fresh_driver = factory

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [],
        },
        category_name="bakery",
    )

    # THEN: the category completes without an unnecessary reset
    assert result["products"] == ["A", "B"]
    assert original_driver.called.count(("quit",)) == 0
    assert factory.calls == 0
    assert not any("Driver reset triggered" in message for _, message in logger.records)


def test_get_products_retries_driver_creation_before_succeeding(monkeypatch):
    # GIVEN: driver recreation fails before eventually succeeding
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    logger = DummyLogger()
    driver = DummyWebDriverHarness()
    original_driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
    )
    driver.driver = original_driver
    driver.logger = logger
    driver.hard_driver_reset = True
    driver.max_pages_per_session = 1
    factory = DummyDriverFactory(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
        failures_before_success=2,
    )
    driver._create_fresh_driver = factory

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [],
        },
        category_name="beauty",
    )

    # THEN: the driver is recreated with retries and the scrape still completes
    assert result["products"] == ["A", "B", "C", "D"]
    assert factory.calls == 3
    assert any(
        level == "INFO" and "WebDriver reset completed:" in message
        for level, message in logger.records
    )


def test_get_products_preserves_page_stats_across_resets(monkeypatch):
    # GIVEN: a multi-page category with a reset occurring mid-scrape
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"], ["E", "F"]],
        page_urls=["page-1", "page-2", "page-3"],
    )
    driver.hard_driver_reset = True
    driver.max_pages_per_session = 1
    driver._create_fresh_driver = DummyDriverFactory(
        pages=[["A", "B"], ["C", "D"], ["E", "F"]],
        page_urls=["page-1", "page-2", "page-3"],
    )

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [{"name": elements[0], "missing": ["price"]}],
        },
        category_name="fruit-veg",
    )

    # THEN: products and incomplete items are preserved across the reset boundary
    assert result["products"] == ["A", "B", "C", "D", "E", "F"]
    assert len(result["incomplete_items"]) == 3
    assert len(result["page_stats"]) == 3


def test_get_products_logs_category_summary_after_reset_run(monkeypatch):
    # GIVEN: a reset-enabled scrape with multiple pages in one category
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    logger = DummyLogger()
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
    )
    driver.logger = logger
    driver.hard_driver_reset = True
    driver.max_pages_per_session = 1
    driver._create_fresh_driver = DummyDriverFactory(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
    )

    # WHEN: the products are retrieved
    WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [],
        },
        category_name="beauty",
    )

    # THEN: the category completion summary is logged after reset processing
    assert any(
        level == "INFO" and "Category beauty: reset_count=" in message
        for level, message in logger.records
    )


def test_get_products_does_not_reset_when_hard_reset_is_disabled(monkeypatch):
    # GIVEN: a multi-page category where threshold is reached but hard reset is disabled
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    logger = DummyLogger()
    driver = DummyWebDriverHarness()
    original_driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
    )
    driver.driver = original_driver
    driver.logger = logger
    driver.hard_driver_reset = False
    driver.max_pages_per_session = 1
    factory = DummyDriverFactory(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
    )
    driver._create_fresh_driver = factory

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [],
        },
        category_name="beauty",
    )

    # THEN: pagination continues without any reset attempt
    assert result["products"] == ["A", "B", "C", "D"]
    assert factory.calls == 0
    assert original_driver.called.count(("quit",)) == 0
    assert not any("Driver reset triggered" in message for _, message in logger.records)


def test_reset_driver_for_next_page_raises_after_max_attempts(monkeypatch):
    # GIVEN: a reset sequence where every fresh driver creation attempt fails
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    logger = DummyLogger()
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        pages=[["A", "B"]],
        page_urls=["page-1"],
    )
    driver.logger = logger
    factory = DummyDriverFactory(failures_before_success=3)
    driver._create_fresh_driver = factory

    # WHEN: the driver is reset for the next page
    # THEN: the final failure is raised after max attempts
    with pytest.raises(RuntimeError, match="driver creation failed"):
        WoolworthsWebDriver._reset_driver_for_next_page(driver, "page-2")

    assert factory.calls == 3
    assert any(
        level == "INFO" and "WebDriver reset retry 1/2" in message
        for level, message in logger.records
    )
    assert any(
        level == "INFO" and "WebDriver reset retry 2/2" in message
        for level, message in logger.records
    )


def test_reset_driver_for_next_page_logs_quit_failure_and_continues(monkeypatch):
    # GIVEN: quitting the old driver fails but a fresh driver can still be created
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    logger = DummyLogger()
    driver = DummyWebDriverHarness()
    old_driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
    )

    def _raise_on_quit():
        raise RuntimeError("quit failed")

    old_driver.quit = _raise_on_quit
    driver.driver = old_driver
    driver.logger = logger
    factory = DummyDriverFactory(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
    )
    driver._create_fresh_driver = factory

    # WHEN: the driver is reset for the next page
    WoolworthsWebDriver._reset_driver_for_next_page(driver, "page-2")

    # THEN: quit failure is logged and reset still completes
    assert factory.calls == 1
    assert driver.driver.current_url == "page-2"
    assert any(
        level == "WARNING"
        and "Failed to quit previous WebDriver before reset" in message
        for level, message in logger.records
    )
    assert any(
        level == "INFO" and "WebDriver reset completed:" in message
        for level, message in logger.records
    )


def test_get_products_skips_reset_when_no_next_page_button(monkeypatch):
    # GIVEN: no next-page button is available while hard reset is enabled and threshold is reached
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    logger = DummyLogger()
    driver = DummyWebDriverHarness()
    original_driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
        next_button_missing=True,
    )
    driver.driver = original_driver
    driver.logger = logger
    driver.hard_driver_reset = True
    driver.max_pages_per_session = 1
    factory = DummyDriverFactory(
        pages=[["A", "B"], ["C", "D"]],
        page_urls=["page-1", "page-2"],
    )
    driver._create_fresh_driver = factory

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda elements, *, page_number: {
            "products": [tile["text"] for tile in elements],
            "incomplete_items": [],
        },
        category_name="beauty",
    )

    # THEN: no next URL is returned and the reset is skipped
    assert result["products"] == ["A", "B"]
    assert factory.calls == 0
    assert original_driver.called.count(("quit",)) == 0


# ============================================================
# Reading text from a product element
# ============================================================


def test_extract_text_returns_empty_for_none_element():
    # GIVEN: a None element
    driver = DummyWebDriverHarness()

    # WHEN: text is retrieved from the element
    result = WoolworthsWebDriver._extract_text_from_product_element(driver, None)

    # THEN: an empty string is returned
    assert result == ""


def test_extract_text_returns_stripped_string_passthrough():
    # GIVEN: a plain string element with surrounding whitespace
    driver = DummyWebDriverHarness()
    text = "  Milk 2L  "

    # WHEN: text is retrieved from the element
    result = WoolworthsWebDriver._extract_text_from_product_element(driver, text)

    # THEN: the string is returned stripped
    assert result == "Milk 2L"


def test_extract_text_uses_element_dot_text():
    # GIVEN: a product element with recognisable text
    driver = DummyWebDriverHarness()
    element = DummyProductElement(text="Bread 1 loaf\n$3.00\n$3.00 / 1EA")

    # WHEN: text is retrieved from the element
    result = WoolworthsWebDriver._extract_text_from_product_element(driver, element)

    # THEN: the element's text is returned verbatim
    assert result == "Bread 1 loaf\n$3.00\n$3.00 / 1EA"


def test_extract_text_shadow_root_fallback_when_text_is_empty():
    # GIVEN: a product element with no directly accessible text
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(script_result="Shadow Product 500g")
    element = DummyProductElement(text="")

    # WHEN: text is retrieved from the element
    result = WoolworthsWebDriver._extract_text_from_product_element(driver, element)

    # THEN: the product text is successfully retrieved
    assert result == "Shadow Product 500g"


def test_extract_text_falls_through_to_shadow_when_text_raises():
    # GIVEN: a product element that errors on direct text access
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(script_result="Shadow Product 500g")
    element = DummyProductElement(raise_on_text=True)

    # WHEN: text is retrieved from the element
    result = WoolworthsWebDriver._extract_text_from_product_element(driver, element)

    # THEN: the product text is successfully retrieved
    assert result == "Shadow Product 500g"


def test_extract_text_stringifies_non_string_shadow_result():
    # GIVEN: a product element whose retrieved text value is not a string
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(script_result=42)
    element = DummyProductElement(text="")

    # WHEN: text is retrieved from the element
    result = WoolworthsWebDriver._extract_text_from_product_element(driver, element)

    # THEN: a string is always returned
    assert isinstance(result, str)


def test_extract_text_propagates_timeout_error_from_shadow_root():
    # GIVEN: a product element that times out during text retrieval
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        script_side_effect=TimeoutError("stale element")
    )
    element = DummyProductElement(text="")

    # WHEN: text is retrieved from the element
    # THEN: a TimeoutError is raised
    with pytest.raises(TimeoutError):
        WoolworthsWebDriver._extract_text_from_product_element(driver, element)


def test_extract_text_propagates_timeout_error_from_element_dot_text():
    # GIVEN: a product element whose text property raises a TimeoutError
    driver = DummyWebDriverHarness()
    element = DummyProductElement(text_error=TimeoutError("stale element"))

    # WHEN: text is retrieved from the element
    # THEN: a TimeoutError is raised
    with pytest.raises(TimeoutError):
        WoolworthsWebDriver._extract_text_from_product_element(driver, element)


def test_extract_text_returns_empty_when_shadow_root_returns_none():
    # GIVEN: a product element whose shadow root extraction returns None
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()  # script_result defaults to None
    element = DummyProductElement(text="")

    # WHEN: text is retrieved from the element
    result = WoolworthsWebDriver._extract_text_from_product_element(driver, element)

    # THEN: an empty string is returned
    assert result == ""


# ============================================================
# get_products – pagination recovery
# ============================================================

RECOVERY_PAGE_URLS = [
    "https://shop.test/browse/a",
    "https://shop.test/browse/a?pageNumber=2",
    "https://shop.test/browse/a?pageNumber=3",
]


def _patch_fast_driver(monkeypatch):
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)


def _script_outcomes(driver, outcomes):
    remaining = list(outcomes)
    driver._advance_outcome = lambda *args, **kwargs: remaining.pop(0)
    return remaining


def _collect(elements, *, page_number):
    return {"products": [tile["text"] for tile in elements], "incomplete_items": []}


def test_build_page_url_sets_page_number_and_keeps_other_params():
    # GIVEN: a category URL with an unrelated query parameter and an old page number
    url = "https://shop.test/browse/a?sort=name&pageNumber=2"

    # WHEN: the URL for page 5 is built
    result = WoolworthsWebDriver._build_page_url(url, 5)

    # THEN: only the page number changes
    assert result == "https://shop.test/browse/a?sort=name&pageNumber=5"


def test_get_products_recovers_from_advance_error_with_fresh_driver(monkeypatch):
    # GIVEN: advancing from page 1 fails with a driver error (e.g. hung browser)
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"], ["E", "F"]], page_urls=RECOVERY_PAGE_URLS
    )
    factory = DummyDriverFactory(
        pages=[["A", "B"], ["C", "D"], ["E", "F"]], page_urls=RECOVERY_PAGE_URLS
    )
    driver._create_fresh_driver = factory
    _script_outcomes(driver, ["error", "end", "end"])

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect, category_name="pantry")

    # THEN: scraping resumes on page 2 using a fresh driver instead of stopping
    assert result["products"] == ["A", "B", "C", "D"]
    assert factory.created_drivers[0].called == [("get", RECOVERY_PAGE_URLS[1])]
    assert any(
        level == "WARNING" and "Pagination recovery 1/3" in message
        for level, message in driver.logger.records
    )


def test_get_products_does_not_trust_missing_next_button_until_reload(monkeypatch):
    # GIVEN: the next button is missing on the first look but present after a reload
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(pages=[["A", "B"]], page_urls=["page-1"])
    remaining = _script_outcomes(driver, ["end", "advanced", "end", "end"])

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: the false end is ignored and scraping continues to the real end
    assert len(result["page_stats"]) == 2
    assert remaining == []


def test_get_products_confirms_real_end_with_single_reload(monkeypatch):
    # GIVEN: the next button is still missing after a reload
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(pages=[["A", "B"]], page_urls=["page-1"])
    reloads = []
    driver.reload_page = lambda: reloads.append(1)
    _script_outcomes(driver, ["end", "end"])

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: pagination ends after exactly one confirming reload
    assert result["products"] == ["A", "B"]
    assert len(reloads) == 1


def test_get_products_keeps_partial_data_when_recovery_keeps_failing(monkeypatch):
    # GIVEN: advancing fails and fresh drivers can never be created
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"]], page_urls=RECOVERY_PAGE_URLS[:2]
    )
    driver._create_fresh_driver = DummyDriverFactory(failures_before_success=100)
    _script_outcomes(driver, ["error"])

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: the scrape stops with the data already collected and logs an error
    assert result["products"] == ["A", "B"]
    assert any(
        level == "ERROR" and "giving up after 3 recovery attempts" in message
        for level, message in driver.logger.records
    )


# ============================================================
# get_products – failures keep the pages already read (known-issues #1)
# ============================================================


def _patch_for_get_products(monkeypatch):
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    monkeypatch.setattr(web_driver_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)


def test_get_products_returns_earlier_pages_and_error_when_a_later_page_crashes(
    monkeypatch,
):
    # GIVEN: a three-page category where the browser crashes reading page 3
    _patch_for_get_products(monkeypatch)
    driver = DummyWebDriverHarness()
    session = DummySeleniumSession(pages=[["A", "B"], ["C", "D"], ["E", "F"]])
    driver.driver = session
    original_find_elements = session.find_elements

    def crashing_find_elements(by, value):
        if session.page_index == 2:
            raise WebDriverException("tab crashed")
        return original_find_elements(by, value)

    session.find_elements = crashing_find_elements
    pages_seen = []

    def callback(texts, *, page_number):
        pages_seen.append(page_number)
        return {"products": [tile["text"] for tile in texts], "incomplete_items": []}

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, callback)

    # THEN: pages 1 and 2 are returned instead of the crash discarding them
    assert pages_seen == [1, 2]
    assert result["products"] == ["A", "B", "C", "D"]
    assert len(result["page_stats"]) == 2

    # AND: the error names the exception and the page it happened on
    assert "WebDriverException" in (result.get("error") or "")
    assert "tab crashed" in (result.get("error") or "")
    assert "page 3" in (result.get("error") or "")
    assert any(
        level == "ERROR" and "Pagination aborted on page 3" in msg
        for level, msg in driver.logger.records
    )


def test_get_products_returns_earlier_pages_when_the_tile_wait_times_out(monkeypatch):
    # GIVEN: the product tiles never appear on page 2
    _patch_for_get_products(monkeypatch)

    class WaitThatTimesOutOnSecondPage(DummyWait):
        def until(self, condition):
            if self.driver.page_index == 1:
                raise TimeoutException("tiles did not load")
            return super().until(condition)

    monkeypatch.setattr(
        web_driver_module, "WebDriverWait", WaitThatTimesOutOnSecondPage
    )
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(pages=[["A", "B"], ["C", "D"]])

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda texts, *, page_number: {
            "products": [tile["text"] for tile in texts],
            "incomplete_items": [],
        },
    )

    # THEN: page 1 is kept and the timeout is reported rather than raised
    assert result["products"] == ["A", "B"]
    assert "TimeoutException" in (result.get("error") or "")


def test_get_products_reports_no_error_on_a_clean_run(monkeypatch):
    # GIVEN: a two-page category with no failures
    _patch_for_get_products(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(
        driver,
        lambda texts, *, page_number: {
            "products": [tile["text"] for tile in texts],
            "incomplete_items": [],
        },
    )

    # THEN: the error field is empty
    assert result["products"] == ["A", "B", "C", "D"]
    assert result.get("error") is None


@pytest.mark.parametrize(
    "script_result, expected",
    [
        (
            ["/shop/productdetails/1/a", "https://x/images/1.jpg"],
            ["/shop/productdetails/1/a", "https://x/images/1.jpg"],
        ),
        (["", "/a", None, 5], ["/a"]),
        ([], []),
        (None, []),
        ("not a list", []),
    ],
)
def test_extract_urls_returns_the_tile_links_and_images(script_result, expected):
    # GIVEN: a tile whose script returns links and images, or something unusable
    driver = DummyWebDriverHarness()
    driver.driver = DummyUrlSession(result=script_result)

    # WHEN: the URLs are extracted from the tile
    result = WoolworthsWebDriver._extract_urls_from_product_element(driver, object())

    # THEN: only the non-empty strings are returned
    assert result == expected


def test_extract_urls_returns_empty_for_text_only_and_failing_elements():
    # GIVEN: a plain text element, and a session whose script raises
    driver = DummyWebDriverHarness()
    driver.driver = DummyUrlSession(error=RuntimeError("stale element"))

    # WHEN: the URLs are extracted from each
    from_text = WoolworthsWebDriver._extract_urls_from_product_element(
        driver, "Milk 2L"
    )
    from_failure = WoolworthsWebDriver._extract_urls_from_product_element(
        driver, object()
    )

    # THEN: both return an empty list instead of raising
    assert from_text == []
    assert from_failure == []


# ============================================================
# Page-read retry – recover from crashes and timeouts mid-category
# ============================================================

RETRY_PAGE_URLS = [
    "https://shop.test/browse/a",
    "https://shop.test/browse/a?pageNumber=2",
    "https://shop.test/browse/a?pageNumber=3",
]
RETRY_PAGES = [["A", "B"], ["C", "D"], ["E", "F"]]


def _record_sleeps(monkeypatch):
    sleeps = []
    monkeypatch.setattr(web_driver_module.time, "sleep", sleeps.append)
    monkeypatch.setattr(web_driver_module.random, "uniform", lambda a, b: 0)
    monkeypatch.setattr(web_driver_module, "WebDriverWait", DummyWait)
    return sleeps


def _crash_when_on_page(session, page_index, exception_factory, times=None):
    """Make reading tiles on one page raise, a limited number of times."""
    original_find_elements = session.find_elements
    state = {"raised": 0}

    def find_elements(by, value):
        if session.page_index == page_index and (
            times is None or state["raised"] < times
        ):
            state["raised"] += 1
            raise exception_factory()
        return original_find_elements(by, value)

    session.find_elements = find_elements


def _retry_driver(factory_pages=RETRY_PAGES):
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(pages=RETRY_PAGES, page_urls=RETRY_PAGE_URLS)
    factory = DummyDriverFactory(pages=factory_pages, page_urls=RETRY_PAGE_URLS)
    driver._create_fresh_driver = factory
    return driver, factory


def test_get_products_recovers_when_the_tab_crashes_while_reading_a_page(monkeypatch):
    # GIVEN: the browser tab crashes while reading page 2, but a fresh driver works
    sleeps = _record_sleeps(monkeypatch)
    driver, factory = _retry_driver()
    _crash_when_on_page(driver.driver, 1, lambda: WebDriverException("tab crashed"))

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect, category_name="pantry")

    # THEN: page 2 is re-read on a fresh driver and the category completes
    assert result["products"] == ["A", "B", "C", "D", "E", "F"]
    assert result.get("error") is None
    assert factory.created_drivers[0].called[0] == ("get", RETRY_PAGE_URLS[1])

    # AND: the retry is logged and counted, without a back-off for a crash
    assert any(
        level == "WARNING" and "Page retry 1/3 on page 2" in message
        for level, message in driver.logger.records
    )
    assert result.get("retries") == 1
    assert not any(seconds >= 30 for seconds in sleeps)


def test_get_products_backs_off_before_retrying_a_tile_wait_timeout(monkeypatch):
    # GIVEN: the tiles never appear on page 1 of the first driver (possible throttle)
    sleeps = _record_sleeps(monkeypatch)
    driver, _ = _retry_driver()

    class WaitThatTimesOutOnce(DummyWait):
        timeouts = 0

        def until(self, condition):
            if WaitThatTimesOutOnce.timeouts < 2:
                WaitThatTimesOutOnce.timeouts += 1
                raise TimeoutException("tiles did not load")
            return super().until(condition)

    monkeypatch.setattr(web_driver_module, "WebDriverWait", WaitThatTimesOutOnce)

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: each retry waits longer than the last before restarting the driver
    assert result["products"] == ["A", "B", "C", "D", "E", "F"]
    assert result.get("retries") == 2
    assert [seconds for seconds in sleeps if seconds >= 30] == [30, 60]


def test_get_products_gives_up_on_a_page_after_the_per_page_budget(monkeypatch):
    # GIVEN: page 2 crashes on every driver, including the fresh ones
    _record_sleeps(monkeypatch)
    driver, factory = _retry_driver()
    _crash_when_on_page(driver.driver, 1, lambda: WebDriverException("tab crashed"))
    original_call = factory.__call__

    def crashing_factory():
        session = original_call()
        _crash_when_on_page(session, 1, lambda: WebDriverException("tab crashed"))
        return session

    driver._create_fresh_driver = crashing_factory

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: exactly three recoveries are attempted before the category stops
    assert factory.calls == 3
    assert result["products"] == ["A", "B"]
    assert "tab crashed" in (result.get("error") or "")
    assert "page 2" in (result.get("error") or "")
    assert result.get("retries") == 3


def test_get_products_stops_retrying_when_the_category_budget_is_spent(monkeypatch):
    # GIVEN: the category has already used its whole retry budget
    _record_sleeps(monkeypatch)
    driver, factory = _retry_driver()
    driver.category_retries = web_driver_module.CATEGORY_RETRY_BUDGET
    _crash_when_on_page(driver.driver, 1, lambda: WebDriverException("tab crashed"))

    # WHEN: page 2 crashes
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: no fresh driver is created and the earlier page is kept
    assert factory.calls == 0
    assert result["products"] == ["A", "B"]
    assert "tab crashed" in (result.get("error") or "")


def test_get_products_retries_a_failed_first_page(monkeypatch):
    # GIVEN: reading page 1 crashes on the first driver
    _record_sleeps(monkeypatch)
    driver, factory = _retry_driver()
    _crash_when_on_page(driver.driver, 0, lambda: WebDriverException("tab crashed"))

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: page 1 is re-read on a fresh driver at its own URL
    assert result["products"] == ["A", "B", "C", "D", "E", "F"]
    assert factory.created_drivers[0].called[0] == (
        "get",
        "https://shop.test/browse/a?pageNumber=1",
    )


def test_get_products_does_not_retry_a_programming_error(monkeypatch):
    # GIVEN: reading a page raises a TypeError (a bug, not a flaky page)
    _record_sleeps(monkeypatch)
    driver, factory = _retry_driver()
    _crash_when_on_page(driver.driver, 0, lambda: TypeError("bad call"))

    # WHEN/THEN: the error surfaces and no driver is restarted
    with pytest.raises(TypeError):
        WoolworthsWebDriver.get_products(driver, _collect)
    assert factory.calls == 0


# ============================================================
# Start-up retry – first navigation to a category
# ============================================================


def test_get_page_restarts_the_driver_after_a_read_timeout(monkeypatch):
    # GIVEN: the first navigation hangs with a read timeout, a fresh driver works
    sleeps = _record_sleeps(monkeypatch)
    driver, factory = _retry_driver()
    driver.category_retries = 4  # left over from a previous category

    def hung_get(url):
        raise RuntimeError("ReadTimeoutError: Read timed out. (read timeout=120)")

    driver.driver.get = hung_get

    # WHEN: the category page is opened
    WoolworthsWebDriver.get_page(driver, RETRY_PAGE_URLS[0])

    # THEN: it waits, restarts the driver at the category URL and carries on
    assert factory.created_drivers[0].called[0] == ("get", RETRY_PAGE_URLS[0])
    assert driver.driver is factory.created_drivers[0]
    assert 30 in sleeps

    # AND: the retry budget starts afresh for the new category
    assert driver.category_retries == 1


def test_get_page_raises_after_the_start_up_budget_is_spent(monkeypatch):
    # GIVEN: navigation keeps timing out on every driver
    _record_sleeps(monkeypatch)
    driver, factory = _retry_driver()

    def hung_get(url):
        raise RuntimeError("ReadTimeoutError: Read timed out. (read timeout=120)")

    driver.driver.get = hung_get
    factory.failures_before_success = 100

    # WHEN/THEN: the failure surfaces so the category is reported as failed
    with pytest.raises(RuntimeError):
        WoolworthsWebDriver.get_page(driver, RETRY_PAGE_URLS[0])


# ============================================================
# Pagination – URL fallback and stop reasons (28-29 Nov fruit-veg on Odyssey)
# ============================================================


def _end_with_reason(driver, reason):
    """Every advance finds no next button, recording why as _advance_outcome does."""

    def outcome(*args, **kwargs):
        driver._pagination_stop_reason = reason
        return "end"

    driver._advance_outcome = outcome


def _record_reloads(driver):
    reloads = []
    driver.reload_page = lambda: reloads.append(1)
    return reloads


def _record_captures(driver):
    captures = []
    driver._capture_failure = lambda exc, attempt, page_number=None, url=None: (
        captures.append((type(exc).__name__, page_number, url))
    )
    return captures


def _page_bar(driver, page_count):
    """The pagination bar shows "Page X of page_count" for the current page."""
    driver._read_page_position = lambda: (driver.driver.page_index + 1, page_count)


def test_missing_next_button_before_the_last_page_goes_to_the_next_page_by_url(
    monkeypatch,
):
    # GIVEN: a 3-page category whose next button never shows
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"], ["E", "F"]], page_urls=RECOVERY_PAGE_URLS
    )
    _page_bar(driver, 3)
    _end_with_reason(driver, "no next link in the page")
    reloads = _record_reloads(driver)

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: pages 2 and 3 are reached by URL, and the bar's "Page 3 of 3" ends
    # pagination without a reload
    assert result["products"] == ["A", "B", "C", "D", "E", "F"]
    assert driver.driver.called == [
        ("get", RECOVERY_PAGE_URLS[1]),
        ("get", RECOVERY_PAGE_URLS[2]),
    ]
    assert reloads == []
    assert (
        "INFO",
        (
            "Next button not usable on page 1 (no next link in the page); "
            "going to page 2 of 3 by URL"
        ),
    ) in driver.logger.records
    assert (
        "INFO",
        "Pagination end on page 3 of 3: no next link in the page",
    ) in driver.logger.records


def test_last_page_shown_by_the_page_bar_ends_without_a_reload(monkeypatch):
    # GIVEN: a single-page category whose bar shows "Page 1 of 1"
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(pages=[["A", "B"]], page_urls=["page-1"])
    _page_bar(driver, 1)
    _end_with_reason(driver, "no next link in the page")
    reloads = _record_reloads(driver)

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: pagination ends at once, with no reload and no page guessed by URL
    assert result["products"] == ["A", "B"]
    assert reloads == []
    assert driver.driver.called == []


def test_missing_next_button_with_unreadable_page_bar_is_confirmed_by_reload(
    monkeypatch,
):
    # GIVEN: a page whose pagination bar can't be read, and no next button
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"]], page_urls=RECOVERY_PAGE_URLS[:2]
    )
    driver._read_page_position = lambda: None
    _end_with_reason(driver, "no next link in the page")
    reloads = _record_reloads(driver)

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: no page is guessed by URL; the end is confirmed by a reload and logged
    assert result["products"] == ["A", "B"]
    assert driver.driver.called == []
    assert len(reloads) == 1
    assert (
        "INFO",
        "Pagination end on page 1 (page count unknown): no next link in the page",
    ) in driver.logger.records


def test_failed_url_advance_is_retried_on_a_fresh_driver(monkeypatch):
    # GIVEN: a 2-page category with no next button, where loading page 2 fails
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        pages=[["A", "B"], ["C", "D"]], page_urls=RECOVERY_PAGE_URLS[:2]
    )
    factory = DummyDriverFactory(
        pages=[["A", "B"], ["C", "D"]], page_urls=RECOVERY_PAGE_URLS[:2]
    )
    driver._create_fresh_driver = factory
    _page_bar(driver, 2)
    _end_with_reason(driver, "no next link in the page")
    _record_reloads(driver)
    captures = _record_captures(driver)

    def failing_get(url):
        raise WebDriverException("tab crashed")

    driver.driver.get = failing_get

    # WHEN: the products are retrieved
    result = WoolworthsWebDriver.get_products(driver, _collect)

    # THEN: the failure is captured and page 2 is read on a fresh driver
    assert result["products"] == ["A", "B", "C", "D"]
    assert captures == [("WebDriverException", 2, RECOVERY_PAGE_URLS[1])]
    assert factory.created_drivers[0].called == [("get", RECOVERY_PAGE_URLS[1])]
    assert any(
        level == "WARNING" and "Going to page 2 by URL failed" in message
        for level, message in driver.logger.records
    )


@pytest.mark.parametrize(
    ("indicator_text", "expected"),
    [
        ("Page 3 of 14", (3, 14)),
        ("Page\n  1\n of \n278", (1, 278)),
        ("", None),
        (None, None),
        ("Showing results", None),
    ],
    ids=["plain", "spread-over-lines", "empty", "no-bar", "unrecognised"],
)
def test_page_position_is_read_from_the_page_bar_text(indicator_text, expected):
    # GIVEN: a pagination bar indicator with this text
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(script_result=indicator_text)

    # WHEN: the page position is read
    position = WoolworthsWebDriver._read_page_position(driver)

    # THEN: the current page and page count are parsed, or None if absent
    assert position == expected


def test_a_failed_page_bar_read_is_treated_as_unreadable():
    # GIVEN: a browser that fails the script reading the bar
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        script_side_effect=WebDriverException("tab crashed")
    )

    # WHEN: the page position is read
    position = WoolworthsWebDriver._read_page_position(driver)

    # THEN: it is unknown, so pagination falls back to the reload check
    assert position is None


def test_pagination_stop_reason_names_a_next_link_that_is_hidden(monkeypatch):
    # GIVEN: a next link that is in the page but not displayed
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(next_button_displayed=False)

    # WHEN: an advance is attempted
    outcome = WoolworthsWebDriver._advance_outcome(driver)

    # THEN: pagination stops, and the reason says the link exists but is hidden
    assert outcome == "end"
    assert "next link in the page but not displayed (a[rel='next']" in (
        driver._pagination_stop_reason
    )


def test_pagination_stop_reason_says_when_there_is_no_next_link(monkeypatch):
    # GIVEN: a page with no next link at all
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(next_button_missing=True)

    # WHEN: an advance is attempted
    outcome = WoolworthsWebDriver._advance_outcome(driver)

    # THEN: pagination stops, and the reason says there is no next link
    assert outcome == "end"
    assert driver._pagination_stop_reason.endswith("no next link in the page")


# ============================================================
# Modal dialogs – the "What's new" promo locks scrolling (29 Nov captures)
# ============================================================


def test_an_open_dialog_is_closed_with_a_click(monkeypatch):
    # GIVEN: a page with an open modal dialog
    _patch_fast_driver(monkeypatch)
    button = DummyCloseButton()
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(dialogs=[DummyDialog(button)])

    # WHEN: dialogs are dismissed
    WoolworthsWebDriver._dismiss_dialogs(driver)

    # THEN: its close button is clicked and the closing is logged
    assert button.events == ["close"]
    assert ("INFO", "Closed a dialog covering page 1") in driver.logger.records


def test_a_dialog_whose_button_cannot_be_clicked_is_closed_by_script(monkeypatch):
    # GIVEN: an open dialog whose close button rejects a normal click
    _patch_fast_driver(monkeypatch)
    button = DummyCloseButton(click_error=WebDriverException("click intercepted"))
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(dialogs=[DummyDialog(button)])
    scripts = []
    driver.driver.execute_script = lambda script, *args: scripts.append((script, args))

    # WHEN: dialogs are dismissed
    WoolworthsWebDriver._dismiss_dialogs(driver)

    # THEN: the button is clicked by script instead
    assert scripts == [("arguments[0].click();", (button,))]
    assert ("INFO", "Closed a dialog covering page 1") in driver.logger.records


@pytest.mark.parametrize(
    "dialogs",
    [
        [],
        [DummyDialog(DummyCloseButton(), displayed=False)],
        [DummyDialog(close_button=None)],
    ],
    ids=["no-dialog", "hidden-dialog", "dialog-without-close-button"],
)
def test_nothing_is_clicked_unless_an_open_dialog_has_a_close_button(
    monkeypatch, dialogs
):
    # GIVEN: no dialog, a hidden one, or one with no close button
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(dialogs=dialogs)

    # WHEN: dialogs are dismissed
    WoolworthsWebDriver._dismiss_dialogs(driver)

    # THEN: nothing is closed
    assert not any("Closed a dialog" in message for _, message in driver.logger.records)
    for dialog in dialogs:
        if dialog.close_button:
            assert dialog.close_button.events == []


def test_a_failed_dialog_check_is_left_to_the_retry_handling(monkeypatch):
    # GIVEN: a crashed tab, so looking for a dialog raises
    _patch_fast_driver(monkeypatch)
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession()

    def crashed(by, value):
        raise WebDriverException("tab crashed")

    driver.driver.find_elements = crashed

    # WHEN/THEN: the error is not swallowed
    with pytest.raises(WebDriverException):
        WoolworthsWebDriver._dismiss_dialogs(driver)


def test_a_page_read_closes_the_dialog_before_scrolling(monkeypatch):
    # GIVEN: a page whose tiles have loaded under an open dialog
    _patch_fast_driver(monkeypatch)
    events = []
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(
        pages=[["A", "B"]], dialogs=[DummyDialog(DummyCloseButton(events))]
    )
    driver.driver.execute_script = lambda script, *args: (
        events.append("scroll") if "scrollTo" in script else None
    )

    # WHEN: the page is read
    WoolworthsWebDriver._read_page(driver, 1)

    # THEN: the dialog is closed first, so the page can scroll
    assert events[0] == "close"
    assert "scroll" in events[1:]


def test_an_advance_closes_a_dialog_that_opened_after_the_page_was_read(
    monkeypatch,
):
    # GIVEN: a dialog over the page when the next button is looked for
    _patch_fast_driver(monkeypatch)
    button = DummyCloseButton()
    driver = DummyWebDriverHarness()
    driver.driver = DummySeleniumSession(dialogs=[DummyDialog(button)])

    # WHEN: an advance is attempted
    WoolworthsWebDriver._advance_outcome(driver)

    # THEN: the dialog is closed before the button is looked for
    assert button.events == ["close"]
