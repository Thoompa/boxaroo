# test_helpers.py
"""
Shared dummy/mock classes for Boxaroo unit tests.
"""

from typing import Any, cast

from Code.file_handler import FileHandler
from Code.category_list_service import CategoryListService
from Code.contracts import (
    CategoryData,
    ISuperMarket,
    ListSize,
    ProductsCallback,
    ProductsPageResult,
    RowSink,
    ProductParseResult,
    IProductParser,
    IWebDriver,
    ILogger,
    LoggingLevel,
    IFileHandler,
)
from Code import diagnostics, failure_capture
from Code.web_driver import DIALOG_CLOSE_BUTTON_SELECTOR, MODAL_DIALOG_SELECTOR
from Code.woolworths.category_data_normaliser import WoolworthsCategoryDataNormaliser
from Code.woolworths.category_source import WoolworthsCategorySource
from Code.woolworths.product_tiles import (
    PRODUCT_GRID_TILE_SELECTOR,
    PRODUCT_TILE_SELECTOR,
)
from Code.woolworths.web_driver import NEXT_BUTTON_LOCATORS, WoolworthsWebDriver


class DummyLogger(ILogger):
    instances: list["DummyLogger"] = []

    def __init__(self, logging_level=None):
        self.logging_level = logging_level or LoggingLevel.INFO
        self.records = []
        DummyLogger.instances.append(self)

    def debug(self, message):
        self.records.append(("DEBUG", message))

    def log(self, message):
        self.records.append(("INFO", message))

    def warning(self, message):
        self.records.append(("WARNING", message))

    def error(self, message):
        self.records.append(("ERROR", message))


class DummyFileHandler(IFileHandler):
    def __init__(self, error_on_init=False):
        if error_on_init:
            raise OSError("permission denied")
        self.saved = []
        self.statuses: dict[str, dict] = {}

    def store_data(self, data):
        self.saved.append(data)

    def write_status(self, category, status):
        self.statuses[category] = status


class DummyWebDriver(IWebDriver):
    def __init__(self, error_on_init=False):
        if error_on_init:
            raise AssertionError("WebDriver should not be created")
        self.called = []
        self.script_response = ""
        self.category_total_items = None
        self.category_total_items_sequence = []
        self.invoke_products_callback = False
        self.products_response: ProductsPageResult = {
            "products": [],
            "incomplete_items": [],
            "page_stats": [],
        }

    def get_page(self, url: str) -> None:
        self.called.append(("get_page", url))

    def get_products(
        self,
        _callback: ProductsCallback | None = None,
        category_name: str | None = None,
    ) -> ProductsPageResult:
        self.called.append(("get_products", category_name))
        if (
            self.invoke_products_callback
            and _callback is not None
            and isinstance(self.products_response, dict)
        ):
            products = cast(list[str], self.products_response.get("products", []))
            callback_result = _callback(products, page_number=1)
            if isinstance(callback_result, dict):
                return {
                    "products": callback_result.get("products", []),
                    "incomplete_items": callback_result.get("incomplete_items", []),
                    "page_stats": self.products_response.get("page_stats", []),
                }
            if isinstance(callback_result, list):
                return {
                    "products": callback_result,
                    "incomplete_items": [],
                    "page_stats": self.products_response.get("page_stats", []),
                }
        return self.products_response

    def quit(self) -> None:
        self.called.append(("quit",))

    def execute_script(self, script: str, *args) -> Any:
        self.called.append(("execute_script", script))
        if callable(self.script_response):
            return self.script_response(script, *args)
        if isinstance(self.script_response, list):
            return self.script_response.pop(0) if self.script_response else ""
        return self.script_response

    def reload_page(self) -> None:
        self.called.append(("reload_page",))

    def get_category_total_items(self) -> int | None:
        self.called.append(("get_category_total_items",))
        if self.category_total_items_sequence:
            return self.category_total_items_sequence.pop(0)
        return self.category_total_items


class DummyPagedWebDriver(DummyWebDriver):
    """Driver double that feeds raw pages through the callback like WebDriver.

    Mirrors the real get_products contract: after `fail_after_pages` pages it
    stops and returns the pages read so far with an error, rather than raising.
    """

    def __init__(
        self,
        pages: list[list[str]],
        fail_after_pages: int | None = None,
        error: str = "WebDriverException: tab crashed (page {page})",
    ):
        super().__init__()
        self.pages = pages
        self.fail_after_pages = fail_after_pages
        self.error = error

    def get_products(
        self,
        _callback: ProductsCallback | None = None,
        category_name: str | None = None,
    ) -> ProductsPageResult:
        assert _callback is not None
        products: list[list[str]] = []
        incomplete: list = []
        page_stats = []
        error = None
        for number, payloads in enumerate(self.pages, start=1):
            if self.fail_after_pages is not None and number > self.fail_after_pages:
                error = self.error.format(page=number)
                break
            result = cast(Any, _callback(payloads, page_number=number))
            products.extend(result["products"])
            incomplete.extend(result["incomplete_items"])
            page_stats.append(
                {
                    "page": number,
                    "product_tiles": len(payloads),
                    "extraction_failures": 0,
                    "scraped": len(result["products"]),
                    "incomplete": len(result["incomplete_items"]),
                }
            )
        return {
            "products": products,
            "incomplete_items": incomplete,
            "page_stats": page_stats,
            "error": error,
        }


class EchoProductParser(IProductParser):
    """Parser double that turns a tile's text straight into a complete product."""

    def parse(self, text: object | None) -> ProductParseResult:
        return {
            "name": str(text),
            "price": "$1.00",
            "unit_price": "$1.00 / 1EA",
            "promotion": "",
            "missing_fields": [],
        }


class DummyProductParser(IProductParser):
    """Configurable test double for IProductParser."""

    def __init__(self):
        self.calls: list[object] = []
        self._queued: list[ProductParseResult] = []
        self._default_response: ProductParseResult = {
            "name": "",
            "price": "",
            "unit_price": "",
            "promotion": "",
            "missing_fields": ["name", "price", "unit_price"],
        }

    def queue_response(self, response: ProductParseResult) -> None:
        """Enqueue a response; returned FIFO until queue is empty."""
        self._queued.append(response)

    def set_default_response(self, response: ProductParseResult) -> None:
        """Set the response returned when the queue is empty."""
        self._default_response = response

    def parse(self, text: object | None) -> ProductParseResult:
        self.calls.append(text)
        if self._queued:
            return self._queued.pop(0)
        return self._default_response


class DummySupermarket(ISuperMarket):
    def __init__(
        self,
        logger=None,
        file_handler=None,
        web_driver=None,
        product_parser=None,
        logic=None,
        categories: list[str] | None = None,
        category_data: dict[str, CategoryData] | None = None,
        products_to_store=None,
        get_categories_error=None,
        get_category_data_error=None,
    ):
        self.file_handler = file_handler
        self.logger = logger
        self.web_driver = web_driver
        self.product_parser = product_parser

        self.logic = logic
        self.categories = categories or []
        self.category_data = category_data or {}
        self.products_to_store = products_to_store
        self.get_categories_error = get_categories_error
        self.get_category_data_error = get_category_data_error
        self.get_categories_called = False
        self.last_list_size = None
        self.last_refresh_category_lists = None
        self.get_category_data_calls: list[str] = []

    def get_categories(
        self,
        list_size: ListSize = ListSize.FULL,
        refresh_category_lists: bool = False,
        category: str | None = None,
    ) -> list[str]:
        if self.logic:
            self.logic(self.logger, list_size, refresh_category_lists)
        self.last_list_size = list_size
        self.last_refresh_category_lists = refresh_category_lists
        self.get_categories_called = True
        if self.get_categories_error is not None:
            raise self.get_categories_error
        if category is not None:
            return [category]
        if self.categories:
            return self.categories
        if self.products_to_store is not None:
            return ["default-category"]
        return self.categories

    def get_category_data(
        self, category_name: str, on_rows: RowSink | None = None
    ) -> CategoryData:
        self.get_category_data_calls.append(category_name)
        if self.get_category_data_error is not None:
            raise self.get_category_data_error
        if category_name in self.category_data:
            data = self.category_data[category_name]
            products = data.get("products")
            if on_rows is not None and isinstance(products, list) and products:
                on_rows(products)
            return data
        products = self.products_to_store if self.products_to_store is not None else []
        if on_rows is not None and products:
            on_rows(products)
        return {
            "category": category_name,
            "total": len(products),
            "products": products,
            "incomplete_items": [],
            "scraped": len(products),
            "incomplete": 0,
        }


class DummyWebDriverHarness(WoolworthsWebDriver):
    def __init__(self, products_response=None):
        self.scripts = []
        self.driver: Any = None
        self.logger = DummyLogger()
        self.hard_driver_reset = False
        self.max_pages_per_session = 12
        self._create_fresh_driver: Any = lambda: DummyWebDriverHarness(
            products_response
        )
        self._category_total_script_response: str | None = None
        self._products_response = products_response or {
            "products": [],
            "incomplete_items": [],
            "page_stats": [],
        }
        self.page_saved = 0

    def execute_script(self, script, *args, **kwargs) -> Any:
        self.scripts.append(script)
        return self._category_total_script_response

    def get_page(self, url):
        pass

    def get_products(
        self,
        _callback: Any | None = None,
        category_name: str | None = None,
    ):
        self.page_saved += 1
        if _callback and "products" in self._products_response:
            _callback(
                cast(list[str], self._products_response["products"]), page_number=1
            )
        return self._products_response

    def quit(self):
        pass

    def reload_page(self):
        pass


class DummyWait:
    def __init__(self, driver, timeout):
        self.driver = driver
        self.timeout = timeout

    def until(self, condition):
        # Call the condition to evaluate it (e.g. presence_of_element_located)
        try:
            return condition(self.driver)
        except Exception:
            # If condition fails, treat it as timeout (element not found)
            raise TimeoutError("Dummy wait timeout")


def make_woolworths_category_source(
    cache_path: str,
    logger: DummyLogger | None = None,
    web_driver: DummyWebDriver | None = None,
    base_url: str = "https://www.woolworths.com.au",
    browse_url: str = "https://www.woolworths.com.au/shop/browse/",
) -> WoolworthsCategorySource:
    logger = logger or DummyLogger()
    web_driver = web_driver or DummyWebDriver()
    service = CategoryListService(cache_path, logger)
    return WoolworthsCategorySource(
        logger=logger,
        web_driver=web_driver,
        category_list_service=service,
        base_url=base_url,
        browse_url=browse_url,
    )


def make_woolworths_category_data_normaliser(
    logger: DummyLogger | None = None,
    web_driver: DummyWebDriver | None = None,
    product_parser: DummyProductParser | None = None,
    browse_url: str = "https://www.woolworths.com.au/shop/browse/",
) -> WoolworthsCategoryDataNormaliser:
    logger = logger or DummyLogger()
    web_driver = web_driver or DummyWebDriver()
    product_parser = product_parser or DummyProductParser()
    return WoolworthsCategoryDataNormaliser(
        logger=logger,
        web_driver=web_driver,
        product_parser=product_parser,
        browse_url=browse_url,
    )


FILE_HANDLER_HEADER = ["name", "price", "unit_price", "promotion"]


def make_file_handler(tmp_path, header=None, file_name="out.csv"):
    """Construct a FileHandler backed by a real temp directory.

    Returns (handler, logger) so callers can inspect log records.
    """
    logger = DummyLogger()
    handler = FileHandler(
        file_name=file_name,
        file_path=str(tmp_path),
        header=FILE_HANDLER_HEADER if header is None else header,
        logger=logger,
    )
    return handler, logger


class DummyNextButton:
    def __init__(self, href, displayed=True, enabled=True):
        self.href = href
        self._displayed = displayed
        self._enabled = enabled

    def is_displayed(self):
        return self._displayed

    def is_enabled(self):
        return self._enabled

    def get_attribute(self, name):
        if name == "href":
            return self.href
        return None


class DummyCloseButton:
    """A dialog's close button; records clicks, or raises like a covered one."""

    def __init__(self, events: list[str] | None = None, click_error=None):
        self.events = events if events is not None else []
        self._click_error = click_error

    def click(self):
        if self._click_error is not None:
            raise self._click_error
        self.events.append("close")


class DummyDialog:
    """A modal dialog covering the page, with or without a close button."""

    def __init__(self, close_button=None, displayed=True):
        self.close_button = close_button
        self._displayed = displayed

    def is_displayed(self):
        return self._displayed

    def find_elements(self, by, value):
        if value == DIALOG_CLOSE_BUTTON_SELECTOR and self.close_button:
            return [self.close_button]
        return []


class DummyProductElement:
    """Configurable test double for a Selenium product element."""

    def __init__(
        self,
        text: str = "",
        raise_on_text: bool = False,
        text_error: Exception | None = None,
    ):
        self._text = text
        self._raise_on_text = raise_on_text
        self._text_error = text_error

    @property
    def text(self):
        if self._text_error is not None:
            raise self._text_error
        if self._raise_on_text:
            raise AttributeError("no text attribute")
        return self._text


class DummyUrlSession:
    """Selenium session double whose script returns a fixed value or raises."""

    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error

    def execute_script(self, script, *args):
        if self.error is not None:
            raise self.error
        return self.result


class DummySeleniumSession:
    def __init__(
        self,
        script_result=None,
        script_side_effect=None,
        next_button_href="page-2",
        next_button_displayed=True,
        next_button_enabled=True,
        next_button_missing=False,
        click_advances_url_to=None,
        mark_incomplete_a=False,
        pages: list[list[str]] | None = None,
        page_urls: list[str] | None = None,
        start_page_index: int = 0,
        next_button_selectors: set[tuple[str, str]] | None = None,
        carousel_tiles: list[str] | None = None,
        product_grid_missing: bool = False,
        dialogs: list[Any] | None = None,
    ):
        self.pages = pages or [["A", "B"], ["C", "D"]]
        self._carousel_tiles = carousel_tiles or []
        self._product_grid_missing = product_grid_missing
        self.dialogs = dialogs or []
        self.page_urls = page_urls or [
            f"page-{index + 1}" for index in range(len(self.pages))
        ]
        self.current_url = self.page_urls[
            min(start_page_index, len(self.page_urls) - 1)
        ]
        self.page_index = start_page_index
        self.called: list[tuple[Any, ...]] = []
        self._script_result = script_result
        self._script_side_effect = script_side_effect
        self._next_button_href = next_button_href
        self._next_button_displayed = next_button_displayed
        self._next_button_enabled = next_button_enabled
        self._next_button_missing = next_button_missing
        self._click_advances_url_to = click_advances_url_to
        self._mark_incomplete_a = mark_incomplete_a
        self._next_button_selectors = (
            set(NEXT_BUTTON_LOCATORS)
            if next_button_selectors is None
            else next_button_selectors
        )

    def get_products_callback(self, elements, *, page_number):
        products = [payload["text"] for payload in elements]
        incomplete_items = []
        if self._mark_incomplete_a and "A" in products:
            incomplete_items.append({"name": "A", "missing": ["unit_price"]})
        return {"products": products, "incomplete_items": incomplete_items}

    def execute_script(self, script, *args):
        if self._script_side_effect is not None:
            raise self._script_side_effect
        if self._click_advances_url_to is not None and "click()" in script:
            self.current_url = self._click_advances_url_to
        return self._script_result

    def find_elements(self, by, value):
        if by == "css selector" and value == PRODUCT_GRID_TILE_SELECTOR:
            return [] if self._product_grid_missing else self.pages[self.page_index]
        if by == "css selector" and value == PRODUCT_TILE_SELECTOR:
            return self.pages[self.page_index] + self._carousel_tiles
        if by == "css selector" and value == MODAL_DIALOG_SELECTOR:
            return self.dialogs
        if (by, value) in self._next_button_selectors:
            # Like a real page: the next link is in the DOM, shown or hidden.
            has_next = self.page_index < len(self.pages) - 1
            if has_next and not self._next_button_missing:
                return [
                    DummyNextButton(
                        self._next_button_href,
                        displayed=self._next_button_displayed,
                    )
                ]
        return []

    def find_element(self, by, value):
        if by == "css selector" and value == PRODUCT_TILE_SELECTOR:
            # Return first product tile for the current page
            tiles = (
                self.pages[self.page_index] if self.page_index < len(self.pages) else []
            )
            if tiles:
                return tiles[0]
            raise Exception("no product tiles")
        if (by, value) in self._next_button_selectors:
            if self._next_button_missing:
                raise Exception("no next button")
            if self.page_index < len(self.pages) - 1:
                next_href = self._next_button_href
                if next_href == "page-2" and self.page_index + 1 < len(self.page_urls):
                    next_href = self.page_urls[self.page_index + 1]
                return DummyNextButton(
                    next_href,
                    displayed=self._next_button_displayed,
                    enabled=self._next_button_enabled,
                )
            raise Exception("no next page")
        raise Exception("unsupported selector")

    def get(self, url):
        self.called.append(("get", url))
        self.current_url = url
        if url in self.page_urls:
            self.page_index = self.page_urls.index(url)
            return

        if url.startswith("page-"):
            try:
                self.page_index = max(0, int(url.split("-", 1)[1]) - 1)
            except ValueError:
                pass

    def quit(self):
        self.called.append(("quit",))


class DummyCaptureSession(DummySeleniumSession):
    """A session that also answers the diagnostics probes (screenshot, source, JS)."""

    def __init__(
        self,
        *,
        body_text="Fresh milk and bread",
        page_source="<html><body>Fresh milk and bread</body></html>",
        probe=None,
        resources=None,
        screenshot_error=None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.body_text = body_text
        self.page_source = page_source
        self.probe = probe
        self.resources = resources if resources is not None else []
        self.screenshot_error = screenshot_error
        self.title = "Dummy shop"

    def save_screenshot(self, path):
        if self.screenshot_error is not None:
            raise self.screenshot_error
        with open(path, "wb") as screenshot:
            screenshot.write(b"png")
        return True

    def get_log(self, name):
        return [
            {"level": "SEVERE", "message": "net::ERR_FAILED https://shop.test/api"},
            {"level": "INFO", "message": "fine"},
        ]

    def execute_script(self, script, *args):
        if script == diagnostics.PAGE_PROBE_SCRIPT:
            return self.probe
        if script == failure_capture.PAGE_STATE_SCRIPT:
            return {
                "title": self.title,
                "ready_state": "complete",
                "tiles_total": 72,
                "tiles_in_grid": 36,
                "body_text": self.body_text,
            }
        if script == failure_capture.RESOURCE_TIMING_SCRIPT:
            return self.resources
        return super().execute_script(script, *args)


class ReadTimeoutError(Exception):
    """Named like urllib3's error for a browser that stopped answering."""


class DummyUnresponsiveSession:
    """Every driver call raises a read timeout; the names called are recorded."""

    def __init__(self):
        self.calls: list[str] = []

    def _hang(self, name):
        self.calls.append(name)
        raise ReadTimeoutError("Read timed out. (read timeout=120)")

    @property
    def current_url(self):
        self._hang("current_url")

    @property
    def page_source(self):
        self._hang("page_source")

    def save_screenshot(self, path):
        self._hang("save_screenshot")

    def execute_script(self, script, *args):
        self._hang("execute_script")

    def get_log(self, name):
        self._hang("get_log")


class DummyBrokenPsutil:
    """A psutil whose every call fails, as when a process has just exited."""

    def Process(self, pid):
        raise RuntimeError("no such process")

    def virtual_memory(self):
        raise RuntimeError("unavailable")

    def swap_memory(self):
        raise RuntimeError("unavailable")


class DummyPsutil:
    """Stands in for the psutil module: one process with two children."""

    class _Process:
        def __init__(self, rss):
            self._rss = rss

        def memory_info(self):
            return type("MemoryInfo", (), {"rss": self._rss})()

    def __init__(self, rss_each=100 * 1024 * 1024):
        self._rss_each = rss_each

    def Process(self, pid):
        process = DummyPsutil._Process(self._rss_each)
        process.children = lambda recursive=False: [
            DummyPsutil._Process(self._rss_each) for _ in range(2)
        ]
        return process

    def virtual_memory(self):
        return type("VirtualMemory", (), {"available": 2048 * 1024 * 1024})()

    def swap_memory(self):
        return type("SwapMemory", (), {"used": 512 * 1024 * 1024})()


class DummyDriverFactory:
    def __init__(
        self,
        *,
        pages: list[list[str]] | None = None,
        page_urls: list[str] | None = None,
        failures_before_success: int = 0,
    ):
        self.pages = pages or [["A", "B"], ["C", "D"]]
        self.page_urls = page_urls or [
            f"page-{index + 1}" for index in range(len(self.pages))
        ]
        self.failures_before_success = failures_before_success
        self.calls = 0
        self.created_drivers: list[DummySeleniumSession] = []

    def __call__(self):
        self.calls += 1
        if self.failures_before_success > 0:
            self.failures_before_success -= 1
            raise RuntimeError("driver creation failed")

        driver = DummySeleniumSession(pages=self.pages, page_urls=self.page_urls)
        driver.quit = lambda: None
        self.created_drivers.append(driver)
        return driver


class DummySupermarketFactory:
    """Test double for supermarket_factory function."""

    def __init__(self, resolved_supermarket=None):
        self.resolved_supermarket = resolved_supermarket or DummySupermarket()
        self.factory_calls = []

    def __call__(
        self,
        supermarket_key,
        file_handler_dep,
        logger_dep,
        web_driver_dep,
        product_parser_dep,
    ):
        self.factory_calls.append(supermarket_key)
        return self.resolved_supermarket
