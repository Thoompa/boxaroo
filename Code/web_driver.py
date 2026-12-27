import os
import shutil
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.webdriver import WebDriver as ChromeWebDriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from abc import abstractmethod
from collections.abc import Callable
from typing import Any, cast
import time
import random
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from Code import diagnostics, failure_capture
from Code.contracts import (
    IncompleteProductItem,
    ILogger,
    IWebDriver,
    PageStats,
    ProductsCallback,
    ProductsPageResult,
    SiteBlockedError,
)

# A modal dialog covering the page, such as the "What's new" promo shown from
# Nov 2026, and its close button. While it is open the page sets
# `body { overflow: hidden }`, which stops scrolling and makes Selenium treat
# everything below the fold, the next button included, as not displayed. The
# side cart is also a role="dialog" but has aria-modal="false", so it is left
# alone.
MODAL_DIALOG_SELECTOR = '[role="dialog"][aria-modal="true"]'
DIALOG_CLOSE_BUTTON_SELECTOR = 'button[aria-label="Close"]'

PAGINATION_ADVANCED = "advanced"
PAGINATION_END = "end"
PAGINATION_ERROR = "error"

MAX_ADVANCE_RECOVERIES = 3
END_CONFIRMATION_WAIT_SECONDS = 10

# Restarts allowed for one page, and across the whole category, before the
# category is given up as partial or failed. A third of a slow category's pages
# needing restarts means the site is throttling us, so keep the total bounded.
PAGE_RETRY_BUDGET = 3
CATEGORY_RETRY_BUDGET = 6
# Seconds to wait before the Nth retry of a timeout (a crash is retried at once).
TIMEOUT_BACKOFF_SECONDS = (30, 60, 120)


class WebDriver(IWebDriver):
    """Browser lifecycle, retries, recovery and pagination shared by every site.

    What differs between supermarkets is left to a subclass per site: the
    attributes below, `_read_page`, `_read_page_position`,
    `get_category_total_items` and, where needed, `_add_site_options`,
    `_prepare_driver` and `_raise_if_blocked`.
    """

    # (by, selector) pairs that find the link to the next page, tried in order.
    next_button_locators: tuple[tuple[str, str], ...] = ()
    # The query parameter holding the page number in a category URL.
    page_query_parameter = "page"
    # Every product tile on the page, and only those in the category's grid.
    # Used for diagnostics here; how tiles are read is up to the subclass.
    product_tile_selector = ""
    product_grid_tile_selector = ""

    # Restarts used so far for the current category (see CATEGORY_RETRY_BUDGET).
    category_retries = 0
    _category_url: str | None = None
    # Diagnostics state (see Code/diagnostics.py). Reset on every driver restart.
    _category_name = ""
    _current_page = 1
    _driver_started_at: float | None = None
    _pages_this_driver = 0
    _last_read_seconds: float | None = None
    _failure_capturer: failure_capture.FailureCapturer | None = None
    _pagination_stop_reason = ""

    @staticmethod
    def _resolve_executable(candidate: str | None) -> str | None:
        if candidate is None:
            return None

        resolved_candidate = candidate.strip()
        if not resolved_candidate:
            return None

        if os.path.sep in resolved_candidate:
            if os.path.isfile(resolved_candidate) and os.access(
                resolved_candidate, os.X_OK
            ):
                return resolved_candidate
            return None

        return shutil.which(resolved_candidate)

    @classmethod
    def _resolve_browser_binary(cls) -> str | None:
        env_browser_binary = cls._resolve_executable(os.getenv("CHROME_BINARY"))
        if env_browser_binary:
            return env_browser_binary

        browser_candidates = (
            "chromium",
            "chromium-browser",
            "google-chrome",
            "google-chrome-stable",
        )
        for browser_candidate in browser_candidates:
            resolved_binary = cls._resolve_executable(browser_candidate)
            if resolved_binary:
                return resolved_binary

        return None

    @classmethod
    def _resolve_chromedriver_binary(cls) -> str | None:
        env_chromedriver = cls._resolve_executable(os.getenv("CHROMEDRIVER"))
        if env_chromedriver:
            return env_chromedriver

        return cls._resolve_executable("chromedriver")

    @staticmethod
    def _build_driver_setup_error(
        browser_binary: str | None,
        chromedriver_binary: str | None,
    ) -> str:
        diagnostics = (
            "Boxaroo could not locate a supported browser and/or chromedriver. "
            f"Detected browser binary: {browser_binary or 'not found'}, "
            f"detected chromedriver: {chromedriver_binary or 'not found'}."
        )
        linux_setup = (
            "Install Chromium and chromedriver, then verify with 'which' commands.\n"
            "- Debian/Ubuntu/Raspberry Pi OS: sudo apt install chromium chromium-driver\n"
            "- Arch/EndeavourOS: sudo pacman -S chromium chromedriver\n"
            "- Fedora: sudo dnf install chromium chromedriver\n"
            "- openSUSE: sudo zypper install chromium chromedriver\n"
            "Verify: which chromium || which google-chrome; which chromedriver\n"
            "For non-standard locations, set CHROME_BINARY and CHROMEDRIVER."
        )
        return f"{diagnostics}\n{linux_setup}"

    @classmethod
    def _resolve_driver_binaries(cls) -> tuple[str, str]:
        browser_binary = cls._resolve_browser_binary()
        chromedriver_binary = cls._resolve_chromedriver_binary()
        if not browser_binary or not chromedriver_binary:
            raise RuntimeError(
                cls._build_driver_setup_error(browser_binary, chromedriver_binary)
            )
        return browser_binary, chromedriver_binary

    def __init__(
        self,
        logger: ILogger,
        headless: bool = False,
        proxy_server: str | None = None,
        hard_driver_reset: bool = False,
        max_pages_per_session: int = 12,
    ):
        self.headless = headless
        self.proxy_server = proxy_server
        self.hard_driver_reset = hard_driver_reset
        self.max_pages_per_session = max_pages_per_session
        self.logger = logger
        self.driver: Any = None
        browser_binary = None
        chromedriver_binary = None
        resolution_error = None
        try:
            browser_binary, chromedriver_binary = self._resolve_driver_binaries()
        except RuntimeError as exc:
            # Keep a setup diagnostic for later if Selenium Manager fallback also fails.
            resolution_error = str(exc)

        # Configure Chrome options
        chrome_options = Options()
        if self.headless:
            chrome_options.add_argument("--headless=new")

        if browser_binary:
            chrome_options.binary_location = browser_binary

        self._add_site_options(chrome_options)
        chrome_options.add_argument("--disable-extensions")
        chrome_options.add_argument("--no-sandbox")
        chrome_options.add_argument("--disable-dev-shm-usage")
        # Lets diagnostics read browser console errors after a failure.
        chrome_options.set_capability("goog:loggingPrefs", {"browser": "SEVERE"})

        # Configure proxy if provided
        if self.proxy_server:
            chrome_options.add_argument(f"--proxy-server={self.proxy_server}")

        # Initialize the driver
        try:
            if browser_binary and chromedriver_binary:
                self.driver = ChromeWebDriver(
                    service=Service(executable_path=chromedriver_binary),
                    options=chrome_options,
                )
            else:
                # Fallback to Selenium Manager for environments where binaries
                # are available via Selenium-managed resolution.
                self.driver = ChromeWebDriver(options=chrome_options)
        except Exception as exc:
            if resolution_error is not None:
                raise RuntimeError(
                    f"{resolution_error}\nSelenium Manager fallback also failed: {exc}"
                ) from exc
            raise

        self._prepare_driver()

        # A desktop-sized window, so the desktop layout is served
        self.driver.set_window_size(1920, 1080)

        self._mark_driver_started()
        self.logger.log(
            diagnostics.format_driver_start(
                diagnostics.describe_driver_start(
                    self.driver,
                    chrome_options.arguments,
                    self.headless,
                    bool(self.proxy_server),
                )
            )
        )

    def _create_fresh_driver(self):
        return type(self)(
            headless=self.headless,
            proxy_server=self.proxy_server,
            hard_driver_reset=self.hard_driver_reset,
            max_pages_per_session=self.max_pages_per_session,
            logger=self.logger,
        )

    def _add_site_options(self, chrome_options: Options) -> None:
        """Add the Chrome options only this site needs. None by default."""

    def _prepare_driver(self) -> None:
        """Set up a newly started browser for this site. Nothing by default."""

    def _raise_if_blocked(self) -> None:
        """Raise SiteBlockedError if the site refused this page.

        Does nothing by default. A site that overrides it is never retried
        after a refusal: the error goes straight up and ends the run.
        """

    @abstractmethod
    def _read_page(
        self, page_number: int
    ) -> tuple[list[Any], list[dict[str, Any]], int]:
        """Return the current page's products, payloads and extraction failures."""

    @abstractmethod
    def _read_page_position(self) -> tuple[int, int] | None:
        """Return (current page, page count), or None when it can't be read."""

    def _wait_until(self, condition: Callable[[Any], Any], timeout: float) -> Any:
        return WebDriverWait(self.driver, timeout).until(condition)

    def get_page(self, url: str) -> None:
        """Open a page, restarting the driver if the browser is hung.

        The retry count is reset here, so each category starts with a full budget.
        """
        self.category_retries = 0
        self._category_url = url
        self._category_name = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
        self._current_page = 1
        self._failure_capturer = failure_capture.FailureCapturer()
        self.logger.log(
            f"Category start stats: category={self._category_name} "
            + diagnostics.format_stats(
                diagnostics.collect_system_stats(), diagnostics.SYSTEM_STAT_KEYS
            )
        )
        attempt = 0
        while True:
            try:
                # Add random delay before navigation (1-3 seconds)
                time.sleep(random.uniform(1, 3))
                self.driver.get(url)
                # Add delay after page load to simulate reading
                time.sleep(random.uniform(2, 5))
                self._raise_if_blocked()
                return
            except SiteBlockedError:
                raise
            except Exception as exc:
                attempt += 1
                if not self._begin_retry(
                    exc, attempt, "Start-up retry", f"on {url}", 1, url
                ):
                    raise
                try:
                    self._reset_driver_for_next_page(url)
                    self._raise_if_blocked()
                    return
                except SiteBlockedError:
                    raise
                except Exception as reset_exc:
                    self.logger.warning(
                        f"Start-up restart failed: {type(reset_exc).__name__}: {reset_exc}"
                    )

    @staticmethod
    def _is_timeout(exc: Exception) -> bool:
        return (
            isinstance(exc, TimeoutException)
            or "timeout" in type(exc).__name__.lower()
            or "timed out" in str(exc).lower()
        )

    def _driver_uptime_seconds(self) -> float | None:
        if self._driver_started_at is None:
            return None
        return time.monotonic() - self._driver_started_at

    def _mark_driver_started(self) -> None:
        self._driver_started_at = time.monotonic()
        self._pages_this_driver = 0

    def _capture_failure(
        self,
        exc: Exception,
        attempt: int,
        page_number: int | None = None,
        url: str | None = None,
    ) -> dict[str, Any]:
        """Save evidence of a browser failure and return the stats gathered.

        Best effort: nothing in here may raise or change how the failure is handled.
        """
        stats: dict[str, Any] = {}
        try:
            page = self._current_page if page_number is None else page_number
            stats = diagnostics.collect_stats(
                self.driver,
                category=self._category_name,
                page=page,
                uptime_s=self._driver_uptime_seconds(),
                pages_this_driver=self._pages_this_driver,
                probe_driver=not diagnostics.is_unresponsive(exc),
                tile_selector=self.product_tile_selector,
            )
            if self._failure_capturer is None:
                self._failure_capturer = failure_capture.FailureCapturer()
            stem = self._failure_capturer.capture(
                self.driver,
                category=self._category_name,
                page=page,
                attempt=attempt,
                exc=exc,
                requested_url=url or self._category_url,
                grid_selector=self.product_grid_tile_selector,
                tile_selector=self.product_tile_selector,
                stats=stats,
                driver_responsive=not stats.get("driver_unresponsive"),
            )
            if stem:
                self.logger.warning(f"Failure capture saved: {stem}")
            elif self._failure_capturer.is_full:
                self.logger.warning(
                    "Failure capture skipped: limit of "
                    f"{self._failure_capturer.max_captures} per category reached"
                )
        except Exception:
            pass
        return stats

    def _begin_retry(
        self,
        exc: Exception,
        attempt: int,
        what: str,
        where: str,
        page_number: int | None = None,
        url: str | None = None,
    ) -> bool:
        """Decide whether to retry after a failure, and wait if so.

        Returns False when the page budget or the category budget is spent. A
        timeout is retried after a growing pause, in case the site is throttling
        us; a crash is retried at once. Evidence is captured first, on every
        failure, including the one that exhausts the budget.
        """
        stats = self._capture_failure(exc, attempt, page_number, url)
        if (
            attempt > PAGE_RETRY_BUDGET
            or self.category_retries >= CATEGORY_RETRY_BUDGET
        ):
            return False
        self.category_retries += 1
        msg = getattr(exc, "msg", None) or str(exc) or repr(exc)
        self.logger.warning(
            f"{what} {attempt}/{PAGE_RETRY_BUDGET} {where} "
            f"(category retries {self.category_retries}/{CATEGORY_RETRY_BUDGET}): "
            f"{type(exc).__name__}: {msg.splitlines()[0] if msg else ''}"
            f" | stats: {diagnostics.format_stats(stats, diagnostics.RETRY_STAT_KEYS)}"
        )
        if self._is_timeout(exc):
            pause = TIMEOUT_BACKOFF_SECONDS[
                min(attempt, len(TIMEOUT_BACKOFF_SECONDS)) - 1
            ]
            self.logger.warning(f"Backing off {pause}s before retrying")
            time.sleep(pause)
        return True

    def execute_script(self, script: str, *args) -> Any:
        # Small delay before executing script
        time.sleep(random.uniform(0.5, 1.5))
        return self.driver.execute_script(script, *args)

    def reload_page(self) -> None:
        time.sleep(random.uniform(1, 2))
        self.driver.refresh()
        time.sleep(random.uniform(2, 4))

    def quit(self) -> None:
        self.driver.quit()

    def _advance_to_next_page(self) -> bool:
        return self._advance_outcome() == PAGINATION_ADVANCED

    def _advance_outcome(self, next_button_timeout: int = 2) -> str:
        """Try to move to the next page and report why we did or did not."""
        self._pagination_stop_reason = ""
        try:
            self._raise_if_blocked()

            # The dialog may have opened after the page was read
            self._dismiss_dialogs()

            # Wait briefly for next button; if not found, we may be at the end.
            try:
                next_button = self._find_next_button(timeout=next_button_timeout)
            except Exception as wait_exc:
                return self._stop_pagination(
                    f"next button not found after {next_button_timeout}s wait "
                    f"({type(wait_exc).__name__}); {self._describe_hidden_next_links()}"
                )

            if not next_button:
                return self._stop_pagination(
                    "next button lookup returned no result; "
                    + self._describe_hidden_next_links()
                )

            if not next_button.is_displayed() or not next_button.is_enabled():
                return self._stop_pagination(
                    "next button is not visible or not enabled"
                )

            current_url = self.driver.current_url
            next_href = (next_button.get_attribute("href") or "").strip()
            self.logger.debug(
                f"Pagination probe: current_url={current_url} next_href={next_href if next_href else '[empty]'}"
            )

            if next_href and next_href != current_url:
                time.sleep(random.uniform(1, 2))
                self.driver.get(next_href)
                time.sleep(random.uniform(3, 6))
                self.logger.debug(
                    f"Pagination via href: navigated_to={self.driver.current_url}"
                )
                return PAGINATION_ADVANCED

            self.driver.execute_script(
                "arguments[0].scrollIntoView({block: 'center'});", next_button
            )
            time.sleep(random.uniform(0.5, 1.0))
            self.driver.execute_script("arguments[0].click();", next_button)
            time.sleep(random.uniform(3, 6))
            advanced = self.driver.current_url != current_url
            self.logger.debug(
                f"Pagination via click: advanced={advanced} new_url={self.driver.current_url}"
            )
            if not advanced:
                return self._stop_pagination(
                    f"clicked next but the URL stayed {current_url}"
                )
            return PAGINATION_ADVANCED
        except SiteBlockedError:
            raise
        except Exception as exc:
            self._capture_failure(exc, 0)
            self.logger.warning(
                f"Pagination error: unexpected error during advancement ({type(exc).__name__}: {exc})"
            )
            return PAGINATION_ERROR

    def _dismiss_dialogs(self) -> None:
        """Close any modal dialog covering the page, as a user would.

        Looks for the dialog first and only then for its close button. An error
        while looking (e.g. a crashed tab) is left to the caller's retry
        handling; closing an open dialog is best effort and never raises.
        """
        dialogs = self.driver.find_elements(By.CSS_SELECTOR, MODAL_DIALOG_SELECTOR)
        for dialog in dialogs:
            try:
                if not dialog.is_displayed():
                    continue
                buttons = dialog.find_elements(
                    By.CSS_SELECTOR, DIALOG_CLOSE_BUTTON_SELECTOR
                )
                if not buttons:
                    self.logger.debug(
                        "A dialog covers the page but has no close button"
                    )
                    continue
                try:
                    buttons[0].click()
                except Exception:
                    # Covered or animating: a script click still closes it
                    self.driver.execute_script("arguments[0].click();", buttons[0])
                time.sleep(random.uniform(0.5, 1.5))
                self.logger.log(f"Closed a dialog covering page {self._current_page}")
            except Exception as exc:
                self.logger.debug(
                    "Could not close a dialog: "
                    f"{type(exc).__name__}: {diagnostics.first_line(str(exc))}"
                )

    def _stop_pagination(self, reason: str) -> str:
        """Record why pagination stopped, for the end-of-category report."""
        self._pagination_stop_reason = reason
        self.logger.debug(f"Pagination stop: {reason}")
        return PAGINATION_END

    def _describe_hidden_next_links(self) -> str:
        """Say which next-link locators match an element that is not displayed.

        Called once no displayed next button was found, so a match here exists
        in the page but is hidden (or appeared after the wait).
        """
        matched = []
        for by, selector in self.next_button_locators:
            try:
                if self.driver.find_elements(by, selector):
                    matched.append(selector)
            except Exception:
                continue
        if not matched:
            return "no next link in the page"
        return f"next link in the page but not displayed ({', '.join(matched)})"

    def _report_pagination_end(
        self, page_number: int, page_count: int | None = None
    ) -> None:
        """Log why pagination ended once the end is confirmed."""
        reason = self._pagination_stop_reason or "reason not recorded"
        where = (
            f"page {page_number} of {page_count}"
            if page_count is not None
            else f"page {page_number} (page count unknown)"
        )
        self.logger.log(f"Pagination end on {where}: {reason}")

    def _advance_by_url(self, base_url: str, page_number: int, page_count: int) -> str:
        """Go to the next page by its URL when the next button can't be used.

        This is the same request following the button's link makes (its href is
        the page-numbered URL); it only skips waiting for the button.
        """
        next_page = page_number + 1
        next_page_url = self._build_page_url(base_url, next_page)
        reason = self._pagination_stop_reason or "reason not recorded"
        self.logger.log(
            f"Next button not usable on page {page_number} ({reason}); "
            f"going to page {next_page} of {page_count} by URL"
        )
        try:
            time.sleep(random.uniform(1, 2))
            self.driver.get(next_page_url)
            time.sleep(random.uniform(3, 6))
        except Exception as exc:
            self._capture_failure(exc, 0, next_page, next_page_url)
            self.logger.warning(
                f"Going to page {next_page} by URL failed: {type(exc).__name__}: {exc}"
            )
            return PAGINATION_ERROR
        return PAGINATION_ADVANCED

    @classmethod
    def _build_page_url(cls, base_url: str, page_number: int) -> str:
        """Return base_url with its page number query parameter set."""
        parts = urlparse(base_url)
        query = [
            (k, v) for k, v in parse_qsl(parts.query) if k != cls.page_query_parameter
        ]
        query.append((cls.page_query_parameter, str(page_number)))
        return urlunparse(parts._replace(query=urlencode(query)))

    def _advance_with_recovery(self, base_url: str, page_number: int) -> bool:
        """Advance to the next page, recovering from hangs and false ends.

        When no next button is found, the pagination bar's "Page X of Y"
        decides: before the last page the next page is loaded by URL, and on
        the last page pagination ends. If the bar can't be read, a missing
        button is only trusted after a reload. A failed advance (e.g. a hung
        browser) is retried on a fresh driver pointed at the next page URL
        instead of silently ending the category.
        """
        outcome = self._advance_outcome()
        if outcome == PAGINATION_END:
            position = self._read_page_position()
            if position is not None:
                current_page, page_count = position
                if current_page >= page_count:
                    self._report_pagination_end(page_number, page_count)
                    return False
                # There are more pages, so go to the next one by URL instead
                # of trusting a missing button.
                outcome = self._advance_by_url(base_url, page_number, page_count)
        for attempt in range(1, MAX_ADVANCE_RECOVERIES + 1):
            if outcome == PAGINATION_ADVANCED:
                return True

            if outcome == PAGINATION_END:
                try:
                    self.reload_page()
                    outcome = self._advance_outcome(END_CONFIRMATION_WAIT_SECONDS)
                except SiteBlockedError:
                    raise
                except Exception as exc:
                    self._capture_failure(exc, attempt)
                    self.logger.warning(
                        f"Pagination end check failed: {type(exc).__name__}: {exc}"
                    )
                    outcome = PAGINATION_ERROR
                if outcome == PAGINATION_END:
                    self._report_pagination_end(page_number)
                    return False
                if outcome == PAGINATION_ADVANCED:
                    self.logger.warning(
                        f"Pagination recovered: next button reappeared after reload on page {page_number}"
                    )
                    return True

            next_page_url = self._build_page_url(base_url, page_number + 1)
            self.logger.warning(
                f"Pagination recovery {attempt}/{MAX_ADVANCE_RECOVERIES}: restarting driver at {next_page_url}"
            )
            try:
                self._reset_driver_for_next_page(next_page_url)
                return True
            except Exception as exc:
                self.logger.error(
                    f"Pagination recovery failed: {type(exc).__name__}: {exc}"
                )
                outcome = PAGINATION_ERROR

        self.logger.error(
            f"Pagination stop: giving up after {MAX_ADVANCE_RECOVERIES} recovery attempts on page {page_number}"
        )
        return False

    def _find_next_button(self, timeout: int = 0) -> Any | None:
        def locate(driver: Any) -> Any | bool:
            for by, selector in self.next_button_locators:
                try:
                    candidate = driver.find_element(by, selector)
                except Exception:
                    continue

                if candidate is None:
                    continue

                try:
                    if not candidate.is_displayed():
                        continue
                except Exception:
                    continue

                self.logger.debug(
                    f"Pagination next selector matched: by={by} selector={selector}"
                )
                return candidate

            return False

        if timeout > 0:
            return self._wait_until(locate, timeout)

        next_button = locate(self.driver)
        return next_button if next_button is not False else None

    def _get_next_page_url(self) -> str | None:
        try:
            next_button = self._find_next_button()
            if next_button is None:
                return None

            if not next_button.is_displayed() or not next_button.is_enabled():
                return None

            current_url = self.driver.current_url
            next_href = (next_button.get_attribute("href") or "").strip()
            if next_href and next_href != current_url:
                return next_href
        except Exception as exc:
            self.logger.warning(
                f"Unable to find next page button: {type(exc).__name__}: {exc}"
            )
            return None

        return None

    def _reset_driver_for_next_page(self, next_page_url: str) -> None:
        old_driver = self.driver
        if old_driver is not None:
            try:
                old_driver.quit()
            except Exception as exc:
                self.logger.warning(
                    f"Failed to quit previous WebDriver before reset: {type(exc).__name__}: {exc}"
                )

        max_attempts = 3
        last_error: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            candidate_driver = None

            try:
                new_driver = self._create_fresh_driver()
                candidate_driver = cast(Any, getattr(new_driver, "driver", new_driver))

                candidate_driver.get(next_page_url)

                self.driver = candidate_driver
                self._mark_driver_started()

                self.logger.log(
                    f"WebDriver reset completed: next_page={next_page_url} attempts={attempt}"
                )
                return
            except Exception as exc:
                if candidate_driver is not None:

                    try:

                        candidate_driver.quit()

                    except Exception as quit_exc:

                        self.logger.warning(
                            f"Failed to quit unsuccessful WebDriver reset attempt: {type(quit_exc).__name__}: {quit_exc}"
                        )

                last_error = exc
                if attempt >= max_attempts:
                    break
                self.logger.log(
                    f"WebDriver reset retry {attempt}/{max_attempts - 1}: {type(exc).__name__}: {exc}"
                )
                time.sleep(2**attempt)

        if last_error is not None:
            self.logger.error(
                f"WebDriver reset failed after {max_attempts} retries: {type(last_error).__name__}: {last_error}"
            )
            raise last_error

    def get_products(
        self,
        _callback: ProductsCallback | None = None,
        category_name: str | None = None,
    ) -> ProductsPageResult:
        """Paginate product tiles and expose only plain text payloads to callback.

        A failure part-way through does not raise: the pages read before it are
        returned with the error text, so the caller keeps them.
        """
        all_data: list[list[str]] = []
        all_incomplete: list[IncompleteProductItem] = []
        page_stats: list[PageStats] = []
        progress = {"page": 0, "resets": 0}
        error = None
        if category_name is not None and not self._category_name:
            # get_page already named the category; keep that label for every line.
            self._category_name = category_name

        try:
            self._collect_pages(
                _callback, all_data, all_incomplete, page_stats, progress
            )
        except TypeError:
            # A TypeError is a programming error in the callback or driver code,
            # not a flaky page; let it surface instead of reporting it as a
            # partial scrape.
            raise
        except SiteBlockedError:
            # Every later page and category would be refused too, so the run
            # has to stop. Pages already read went through the callback.
            raise
        except Exception as exc:
            msg = getattr(exc, "msg", None) or str(exc) or repr(exc)
            error = f"{type(exc).__name__}: {msg} (page {progress['page']})"
            self.logger.error(
                f"Pagination aborted on page {progress['page']} after "
                f"{len(page_stats)} pages read: {type(exc).__name__}: {msg}"
            )

        if category_name is not None:
            self.logger.log(
                f"Category {category_name}: reset_count={progress['resets']} "
                f"pages_processed={progress['page']}"
            )

        return {
            "products": all_data,
            "incomplete_items": all_incomplete,
            "page_stats": page_stats,
            "error": error,
            "retries": self.category_retries,
        }

    def _read_page_with_retries(
        self, base_url: str, page_number: int
    ) -> tuple[list[Any], list[dict[str, Any]], int]:
        """Read one page's tiles, restarting the driver at that page on failure.

        Only the browser work is retried; the caller's callback runs afterwards,
        so a bug there is never mistaken for a flaky page. A TypeError is a bug
        in the driver code and surfaces immediately.
        """
        attempt = 0
        while True:
            try:
                started = time.monotonic()
                result = self._read_page(page_number)
            except (TypeError, SiteBlockedError):
                raise
            except Exception as exc:
                attempt += 1
                if not self._begin_retry(
                    exc,
                    attempt,
                    "Page retry",
                    f"on page {page_number}",
                    page_number,
                    self._build_page_url(base_url, page_number),
                ):
                    raise
                try:
                    self._reset_driver_for_next_page(
                        self._build_page_url(base_url, page_number)
                    )
                except Exception as reset_exc:
                    self.logger.warning(
                        f"Page restart failed: {type(reset_exc).__name__}: {reset_exc}"
                    )
            else:
                self._log_page_stats(page_number, len(result[0]), started)
                return result

    def _log_page_stats(self, page_number: int, grid_tiles: int, started: float):
        """Log one parseable line of resource stats for the page just read."""
        try:
            self._pages_this_driver += 1
            stats = diagnostics.collect_stats(
                self.driver,
                category=self._category_name,
                page=page_number,
                grid_tiles=grid_tiles,
                read_s=time.monotonic() - started,
                uptime_s=self._driver_uptime_seconds(),
                pages_this_driver=self._pages_this_driver,
                tile_selector=self.product_tile_selector,
            )
            self.logger.log(f"Page stats: {diagnostics.format_stats(stats)}")
        except Exception:
            pass

    def _collect_pages(
        self,
        _callback: ProductsCallback | None,
        all_data: list[list[str]],
        all_incomplete: list[IncompleteProductItem],
        page_stats: list[PageStats],
        progress: dict[str, int],
    ) -> None:
        """Walk the category page by page, appending results in place."""
        page_number = 0
        reset_count = 0
        pages_since_reset = 0
        hard_reset_enabled = self.hard_driver_reset
        reset_threshold = self.max_pages_per_session
        base_url = None

        while True:
            page_number += 1
            progress["page"] = page_number
            self._current_page = page_number
            pages_since_reset += 1

            if base_url is None:
                base_url = self._category_url or self.driver.current_url

            product_elements, product_payloads, extraction_failures = (
                self._read_page_with_retries(base_url, page_number)
            )

            page_products_count = 0
            page_incomplete_count = 0
            if _callback:
                callback_result = _callback(product_payloads, page_number=page_number)
                if isinstance(callback_result, dict):
                    products = callback_result.get("products", [])
                    incomplete_items = callback_result.get("incomplete_items", [])
                    all_data.extend(products)
                    all_incomplete.extend(incomplete_items)
                    page_products_count = len(products)
                    page_incomplete_count = len(incomplete_items)
                else:
                    all_data.extend(callback_result)
                    page_products_count = len(callback_result)

            page_stats.append(
                {
                    "page": page_number,
                    "product_tiles": len(product_elements),
                    "extraction_failures": extraction_failures,
                    "scraped": page_products_count,
                    "incomplete": page_incomplete_count,
                }
            )

            if hard_reset_enabled and pages_since_reset >= reset_threshold:
                next_page_url = self._get_next_page_url()
                if next_page_url:
                    self.logger.log(
                        f"Driver reset triggered: pages_processed={pages_since_reset} reset_count={reset_count + 1}"
                    )
                    reset_count += 1
                    progress["resets"] = reset_count
                    pages_since_reset = 0
                    self._reset_driver_for_next_page(next_page_url)
                    continue

            if not self._advance_with_recovery(base_url, page_number):
                break
