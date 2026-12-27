"""Runs the Coles scraper in headless Chrome against rebuilt Coles pages.

A local web server stands in for coles.com.au, so page navigation, reading and
storage are the real thing without a request to the live site. Skipped when
Chrome isn't available.
"""

import csv
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from Code import web_driver
from Code.category_list_service import CategoryListService
from Code.coles import Coles
from Code.coles_category_data_normaliser import ColesCategoryDataNormaliser
from Code.coles_category_source import ColesCategorySource
from Code.coles_web_driver import ColesWebDriver
from Code.contracts import ListSize
from Code.file_handler import FileHandler
from Code.scrape_coordinator import ScrapeCoordinator
from Tests.test_helpers import DummyLogger, DummyProductParser

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "coles"
HEADER = ["Product Name", "Price", "Unit Price", "Promotion", "SKU"]


class SavedColesSite:
    """Serves the rebuilt category pages, refusing every page from `block_from` on."""

    def __init__(self, block_from: int | None = None):
        self.block_from = block_from
        self.requested: list[str] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                url = urlparse(self.path)
                if not url.path.startswith("/browse/"):
                    self.send_error(404)
                    return
                site.requested.append(self.path)
                page = int(parse_qs(url.query).get("page", ["1"])[0])
                blocked = site.block_from is not None and page >= site.block_from
                name = "blocked.html" if blocked else f"bakery-page-{page}.html"
                self.send_response(403 if blocked else 200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write((FIXTURE_DIR / name).read_bytes())

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def serve_coles():
    """Returns serve(block_from=None) -> a running SavedColesSite."""
    sites = []

    def serve(block_from: int | None = None) -> SavedColesSite:
        sites.append(SavedColesSite(block_from))
        return sites[-1]

    yield serve
    for site in sites:
        site.close()


@pytest.fixture(scope="module")
def coles_browser():
    try:
        browser = ColesWebDriver(logger=DummyLogger(), headless=True)
    except Exception as exc:
        pytest.skip(f"Chrome is not available: {type(exc).__name__}: {exc}")
    yield browser
    browser.quit()


@pytest.fixture
def scrape(coles_browser, monkeypatch, tmp_path):
    """Returns scrape(site, **run options) -> (summary, rows, status, logger)."""
    monkeypatch.setattr(web_driver.time, "sleep", lambda _: None)

    def run(site: SavedColesSite, **options):
        logger = DummyLogger()
        coles_browser.logger = logger
        browse_url = f"{site.url}/browse/"
        adapter = Coles(None, logger, coles_browser, DummyProductParser())
        adapter.category_source = ColesCategorySource(
            logger=logger,
            web_driver=coles_browser,
            category_list_service=CategoryListService(
                str(tmp_path / "lists.json"), logger
            ),
            base_url=site.url,
            browse_url=browse_url,
        )
        adapter.category_data_normaliser = ColesCategoryDataNormaliser(
            logger=logger, web_driver=coles_browser, browse_url=browse_url
        )
        files = FileHandler("out.csv", str(tmp_path), HEADER, logger)
        summary = ScrapeCoordinator(adapter, logger, files).run(**options)
        with open(tmp_path / "out.csv", newline="") as csv_file:
            rows = list(csv.reader(csv_file))[1:]
        status_path = tmp_path / "out.csv.status.json"
        status = (
            json.loads(status_path.read_text())["categories"]
            if status_path.exists()
            else {}
        )
        return summary, rows, status, logger

    return run


def test_a_category_is_scraped_across_its_pages(scrape, serve_coles):
    # GIVEN: a Coles category of two pages, with one product advertised on both
    site = serve_coles()

    # WHEN: the category is scraped
    summary, rows, status, logger = scrape(site, category="bakery")

    # THEN: every product is stored once, with its offers, and nothing else is
    assert rows == [
        [
            "Coles White Dinner Rolls 6 Pack | 220g",
            "$2.60",
            "$1.18 / 100G",
            "Save $0.30; Was $2.90",
            "1597180",
        ],
        [
            "Golden Crumpet Square 6 Pack | 425g",
            "$3.80",
            "$0.89 / 100G",
            "Save $1.60; Was $5.40",
            "6034275",
        ],
        [
            "Mr Kipling Cherry Bakewell Tarts 6 Pack | 250g",
            "$6.90",
            "$2.76 / 100G",
            "",
            "1777410",
        ],
        [
            "Coles Bakery Fresh Cream Chocolate Eclairs | 2 Pack",
            "$5.00",
            "$2.50 / 1EA",
            "",
            "7801201",
        ],
        [
            "Golden Crumpet Rounds Original | 300g",
            "$5.20",
            "$1.73 / 100G",
            "Pick any 2 for $5.60",
            "332383",
        ],
        [
            "Coles Bakery Lamington Long John | 2 Pack",
            "$6.50",
            "$3.25 / 1EA",
            "",
            "4147850",
        ],
        [
            "Coles Christmas Traditional Fruit Mince Pies 6 Pack | 360g",
            "$2.00",
            "$0.56 / 100G",
            "Save $2.00; Was $4.00",
            "3520517",
        ],
    ]

    # AND: the run is reported complete against the site's own total
    assert summary.ok
    assert status["bakery"]["state"] == "complete"
    assert status["bakery"]["expected_total"] == 7
    assert status["bakery"]["pages_committed"] == 2

    # AND: the location the prices are for is in the log
    assert any(
        "store 7674" in message and "Melbourne 3000" in message
        for _, message in logger.records
    )

    # AND: the pages were reached by following the next link, once each (the
    # first request found the category list)
    assert site.requested == [
        "/browse/bakery",
        "/browse/bakery",
        "/browse/bakery?page=2",
    ]
    assert not any("by URL" in message for _, message in logger.records)


def test_a_cached_category_is_opened_without_looking_it_up(
    scrape, serve_coles, tmp_path
):
    # GIVEN: a category list saved by an earlier run
    site = serve_coles()
    logger = DummyLogger()
    service = CategoryListService(str(tmp_path / "lists.json"), logger)
    service.save(service.refresh([{"name": "bakery", "count": 588}]), ["bakery"])

    # WHEN: one of its categories is scraped
    summary, _, _, _ = scrape(site, category="bakery")

    # THEN: only the category's own pages are requested
    assert summary.ok
    assert site.requested == ["/browse/bakery", "/browse/bakery?page=2"]


def test_categories_and_sizes_are_found_in_one_page(
    coles_browser, serve_coles, monkeypatch, tmp_path
):
    # GIVEN: a Coles site and no saved category list
    monkeypatch.setattr(web_driver.time, "sleep", lambda _: None)
    site = serve_coles()
    logger = DummyLogger()
    service = CategoryListService(str(tmp_path / "lists.json"), logger)
    source = ColesCategorySource(
        logger, coles_browser, service, site.url, f"{site.url}/browse/"
    )

    # WHEN: the categories for a full run are requested
    categories = source.get_categories(ListSize.FULL)

    # THEN: the real departments are returned, smallest first, leaving out the
    # seasonal grouping and the category Coles itself excludes
    assert categories == ["big-pack-value", "bakery", "pantry"]
    assert service.load_cached_lists()["category_product_totals"] == {
        "bakery": 588,
        "pantry": 6104,
        "big-pack-value": 78,
    }

    # AND: it took a single page load
    assert site.requested == ["/browse/bakery"]


def test_a_refused_run_stops_after_one_request(scrape, serve_coles):
    # GIVEN: a Coles site whose bot protection refuses us
    site = serve_coles(block_from=1)

    # WHEN: a category is scraped
    summary, rows, _, logger = scrape(site, category="bakery")

    # THEN: the run is reported as blocked, not as an empty or finished category
    assert summary.blocked
    assert not summary.ok
    assert rows == []
    assert any(
        level == "ERROR" and "Coles refused the page" in message
        for level, message in logger.records
    )

    # AND: the refusal is respected: nothing is requested again
    assert site.requested == ["/browse/bakery"]


def test_a_refusal_part_way_keeps_the_pages_already_read(scrape, serve_coles, tmp_path):
    # GIVEN: a Coles site that starts refusing us on the second page
    site = serve_coles(block_from=2)
    service = CategoryListService(str(tmp_path / "lists.json"), DummyLogger())
    service.save(service.refresh([{"name": "bakery", "count": 588}]), ["bakery"])

    # WHEN: the category is scraped
    summary, rows, status, _ = scrape(site, category="bakery")

    # THEN: the first page's products are kept and the category is marked partial
    assert summary.blocked
    assert [row[-1] for row in rows] == ["1597180", "6034275", "1777410"]
    assert status["bakery"]["state"] == "partial"
    assert status["bakery"]["rows_written"] == 3
    assert "SiteBlockedError" in status["bakery"]["error"]

    # AND: the refused page is not requested again
    assert site.requested == ["/browse/bakery", "/browse/bakery?page=2"]


def test_the_browser_does_not_hide_that_it_is_automated(coles_browser):
    # GIVEN: a browser started for Coles

    # WHEN: the page asks whether it is automated
    automated = coles_browser.driver.execute_script("return navigator.webdriver")

    # THEN: it says so
    assert automated is True
