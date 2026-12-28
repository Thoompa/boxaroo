"""Run the scraper's in-page JavaScript against saved HTML in a real browser.

The unit tests stub out the browser, so they can't tell when Woolworths changes
its markup. These tests load snapshots into headless Chrome from disk (no
network, no bot detection) and call the real scraper methods on them.

- `*_current.html` are real captures; refresh them with
  `python Scripts/capture_dom_fixtures.py` and review the diff.
- Inline snippets and `*_legacy*` markup are hand-written to pin down older
  markup the scraper must keep supporting.
"""

from pathlib import Path

import pytest

from Code import web_driver
from Code.woolworths import category_source as woolworths_category_source
from Code.woolworths.product_parser import ProductParser
from Code.woolworths.product_tiles import PRODUCT_GRID_TILE_SELECTOR
from Code.woolworths.web_driver import WoolworthsWebDriver
from Tests.test_helpers import (
    DummyLogger,
    make_woolworths_category_data_normaliser,
    make_woolworths_category_source,
)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "dom"
STABLE_CATEGORIES = ["fruit-veg", "dairy-eggs-fridge", "pantry", "bakery"]


@pytest.fixture(scope="session")
def selenium_driver():
    """Headless Chrome shared by these tests; skipped when Chrome isn't available."""
    try:
        browser = WoolworthsWebDriver(logger=DummyLogger(), headless=True)
    except Exception as exc:
        pytest.skip(f"Chrome is not available: {type(exc).__name__}: {exc}")
    yield browser.driver
    browser.quit()


class SavedPageBrowser:
    """The slice of IWebDriver the scraper uses, backed by a page on disk."""

    def __init__(self, selenium_driver, page_path: Path):
        self.selenium_driver = selenium_driver
        self.page_path = page_path

    def get_page(self, _url: str) -> None:
        self.selenium_driver.get(self.page_path.as_uri())

    def execute_script(self, script: str, *args):
        return self.selenium_driver.execute_script(script, *args)


@pytest.fixture
def saved_page(selenium_driver, tmp_path):
    """Returns open_page(html_or_path) -> browser showing that markup."""

    def open_page(content: str | Path) -> SavedPageBrowser:
        if isinstance(content, Path):
            page_path = content
        else:
            page_path = tmp_path / "page.html"
            page_path.write_text(
                f'<!doctype html><meta charset="utf-8">{content}', encoding="utf-8"
            )
        browser = SavedPageBrowser(selenium_driver, page_path)
        browser.get_page("")
        return browser

    return open_page


@pytest.fixture(autouse=True)
def no_retry_sleeps(monkeypatch):
    monkeypatch.setattr(woolworths_category_source.time, "sleep", lambda _: None)


def discover_categories(browser, tmp_path):
    source = make_woolworths_category_source(
        cache_path=str(tmp_path / "cache.json"), web_driver=browser
    )
    return source._get_supermarket_categories()


def read_total(browser):
    return WoolworthsWebDriver.get_category_total_items(browser)


# ============================================================
# Browse menu discovery
# ============================================================


def test_menu_discovery_reads_current_markup(saved_page, tmp_path):
    # GIVEN: a capture of the current Woolworths browse menu
    browser = saved_page(FIXTURE_DIR / "menu_current.html")

    # WHEN: categories are discovered
    categories = discover_categories(browser, tmp_path)

    # THEN: the usual categories are found once each, with absolute links
    names = [item["name"] for item in categories]
    assert len(names) >= 15
    assert len(names) == len(set(names))
    assert not [name for name in STABLE_CATEGORIES if name not in names]
    for item in categories:
        assert (
            item["href"] == f"https://www.woolworths.com.au/shop/browse/{item['name']}"
        )


@pytest.mark.parametrize(
    "link_attributes",
    [
        'class="item ng-star-inserted"',
        'class="item"',
    ],
    ids=["item-and-ng-star-inserted-classes", "item-class"],
)
def test_menu_discovery_still_reads_legacy_markup(
    saved_page, tmp_path, link_attributes
):
    # GIVEN: the older menu markup, where links carried an "item" class
    browser = saved_page(
        f'<a {link_attributes} href="/shop/browse/fruit-veg">Fruit & Veg</a>'
        f'<a {link_attributes} href="/shop/browse/pantry">Pantry</a>'
    )

    # WHEN: categories are discovered
    categories = discover_categories(browser, tmp_path)

    # THEN: the categories are still found
    assert [item["name"] for item in categories] == ["fruit-veg", "pantry"]


def test_menu_discovery_normalises_links(saved_page, tmp_path):
    # GIVEN: links with a query string, a trailing slash, a fragment and a repeat
    browser = saved_page(
        '<a href="/shop/browse/pantry?filter=x">Pantry</a>'
        '<a href="/shop/browse/bakery/">Bakery</a>'
        '<a href="/shop/browse/deli#top">Deli</a>'
        '<a href="/shop/browse/pantry">Pantry again</a>'
        '<a href="/shop/other/page">Not a category</a>'
    )

    # WHEN: categories are discovered
    categories = discover_categories(browser, tmp_path)

    # THEN: names are clean, repeats are dropped and other links are ignored
    assert [item["name"] for item in categories] == ["pantry", "bakery", "deli"]


def test_menu_discovery_opens_the_browse_menu_first(saved_page, tmp_path):
    # GIVEN: a page whose category links only appear once "Browse Products" is clicked
    browser = saved_page(
        '<button aria-label="Browse Products" onclick="'
        "document.body.insertAdjacentHTML('beforeend',"
        "'<a href=\\'/shop/browse/fruit-veg\\'>Fruit</a>')\">Browse products</button>"
    )

    # WHEN: categories are discovered
    categories = discover_categories(browser, tmp_path)

    # THEN: the menu was opened and the category found
    assert [item["name"] for item in categories] == ["fruit-veg"]


def test_menu_discovery_returns_nothing_when_markup_is_unrecognised(
    saved_page, tmp_path
):
    # GIVEN: a menu whose links no longer point at /shop/browse/
    browser = saved_page('<a href="/browse/fruit-veg">Fruit</a>')

    # WHEN: categories are discovered
    categories = discover_categories(browser, tmp_path)

    # THEN: nothing is found, which callers treat as a discovery failure
    assert categories == []


# ============================================================
# Category product total
# ============================================================


def test_category_total_reads_current_markup(saved_page):
    # GIVEN: a capture of the current category page product count
    browser = saved_page(FIXTURE_DIR / "category_total_current.html")

    # WHEN/THEN: the total is read from "1 – to 36 of 676 Products"
    assert read_total(browser) == 676


@pytest.mark.parametrize(
    ("markup", "expected_total"),
    [
        ('<div class="ais-Stats-text">1-36 of 1,234 results</div>', 1234),
        ('<span class="search-result-count">88 results</span>', 88),
        ("<p>Displaying 1 - 36 of 5,000 products</p>", 5000),
        ("<p>1 - 36 of 2,048 products</p>", 2048),
        ("<wc-product-tile></wc-product-tile>" * 3, 3),
    ],
    ids=[
        "ais-stats",
        "result-count-class",
        "displaying-text",
        "range-text",
        "tile-count-fallback",
    ],
)
def test_category_total_still_reads_older_markup(saved_page, markup, expected_total):
    # GIVEN: older markup, or no count element at all
    browser = saved_page(markup)

    # WHEN/THEN: the total is still read, falling back to the page text and tiles
    assert read_total(browser) == expected_total


def test_category_total_reads_zero_from_a_page_that_has_not_loaded(saved_page):
    # GIVEN: a page with no count and no product tiles, as while still loading
    browser = saved_page("<main></main>")

    # WHEN/THEN: zero is returned, not None (known issue 3: callers can't tell
    # "not loaded yet" from "empty category")
    assert read_total(browser) == 0


# ============================================================
# Product tiles
# ============================================================

# Two tile markups. Legacy (to Nov 2026): each tile is a wc-product-tile custom
# element inside a product-tile_component_product-tile__* div. V2 (from 8 Nov
# 2026): that div holds the product itself. The wrapper classes are those of the
# live category page, where "Most Popular" is a horizontal-mode carousel of
# unrelated products beside the product grid.
GRID_OPEN = """
<div class="grid-mode_component_grid-collection-container__2dKAg grid-mode_component_no-title__1EhBp">
  <div class="grid-v2 grid-mode_component_scrollable-content__O07_H grid-mode_component_grid-product__Flts8">
"""
GRID_CLOSE = "</div></div>"
CAROUSEL_OPEN = """
<div class="horizontal-mode_component_container__Nnw_7">
  <div class="horizontal-mode_component_header-container__EaBRO"><h2>Most Popular</h2></div>
  <div class="horizontal-mode_component_card-list__2fbaN">
"""
CAROUSEL_CLOSE = "</div></div>"


def legacy_tile(tile_id):
    return (
        '<div class="product-tile_component_product-tile__rcGmj">'
        f'<wc-product-tile id="{tile_id}"></wc-product-tile></div>'
    )


def v2_tile(tile_id):
    return (
        f'<div id="{tile_id}" class="product-tile_component_product-tile__KXWs5 '
        'product-tile_component_format-card__l4syi">'
        '<div class="product-tile_component_container__5xeBJ">Tile</div></div>'
    )


def grid_and_carousel(make_tile):
    grid = GRID_OPEN + "".join(make_tile(f"grid-{n}") for n in (1, 2, 3)) + GRID_CLOSE
    carousel = (
        CAROUSEL_OPEN
        + "".join(make_tile(f"popular-{n}") for n in (1, 2))
        + CAROUSEL_CLOSE
    )
    return grid, carousel


def tile_ids(browser, selector):
    return browser.execute_script(
        "return Array.from(document.querySelectorAll(arguments[0]))"
        ".map(function (tile) { return tile.id; });",
        selector,
    )


def tile_reader(selenium_driver):
    """A WebDriver using the test browser, without starting a second Chrome."""
    reader = WoolworthsWebDriver.__new__(WoolworthsWebDriver)
    reader.driver = selenium_driver
    reader.logger = DummyLogger()
    return reader


@pytest.mark.parametrize("make_tile", [legacy_tile, v2_tile], ids=["legacy", "v2"])
@pytest.mark.parametrize(
    "carousel_first", [True, False], ids=["carousel-first", "grid-first"]
)
def test_product_grid_selector_leaves_out_carousel_tiles(
    saved_page, make_tile, carousel_first
):
    # GIVEN: a category page with a product grid and a "Most Popular" carousel
    grid, carousel = grid_and_carousel(make_tile)
    browser = saved_page(carousel + grid if carousel_first else grid + carousel)

    # WHEN: tiles are selected with the product grid selector
    ids = tile_ids(browser, PRODUCT_GRID_TILE_SELECTOR)

    # THEN: only the grid's tiles are found, each once (a legacy tile's wrapper
    # div is not counted as a tile of its own)
    assert ids == ["grid-1", "grid-2", "grid-3"]


def test_product_grid_selector_reads_a_page_mixing_both_markups(saved_page):
    # GIVEN: a grid holding a legacy tile and a v2 tile
    browser = saved_page(GRID_OPEN + legacy_tile("old") + v2_tile("new") + GRID_CLOSE)

    # WHEN: tiles are selected with the product grid selector
    ids = tile_ids(browser, PRODUCT_GRID_TILE_SELECTOR)

    # THEN: both are found, once each
    assert ids == ["old", "new"]


@pytest.mark.parametrize("make_tile", [legacy_tile, v2_tile], ids=["legacy", "v2"])
def test_category_total_counts_only_grid_tiles_when_no_count_is_shown(
    saved_page, make_tile
):
    # GIVEN: a page with no result count, a product grid and a carousel
    grid, carousel = grid_and_carousel(make_tile)
    browser = saved_page(carousel + grid)

    # WHEN: the total is read
    total = read_total(browser)

    # THEN: the carousel tiles are not counted
    assert total == 3


def test_product_tiles_are_read_from_current_markup(saved_page, selenium_driver):
    # GIVEN: a capture of the current product grid (v2 tiles, first 4 kept)
    saved_page(FIXTURE_DIR / "product_grid_current.html")
    reader = tile_reader(selenium_driver)

    normaliser = make_woolworths_category_data_normaliser(
        product_parser=ProductParser(DummyLogger())
    )

    # WHEN: the tiles are found, read and parsed as during a scrape
    payloads = [
        {
            "text": reader._extract_text_from_product_element(tile),
            "urls": reader._extract_urls_from_product_element(tile),
        }
        for tile in reader._find_product_tiles()
    ]
    result = normaliser._get_products_data(payloads)

    # THEN: every tile gives a complete product with its stockcode
    assert len(result["products"]) == 4
    assert result["incomplete_items"] == []
    for name, price, unit_price, _promotion, sku in result["products"]:
        assert name and price.startswith("$") and "/" in unit_price
        assert sku.isdigit()


# ============================================================
# Modal dialogs
# ============================================================

# The "What's new" promo and the side cart as on the live page (29 Nov 2026
# capture). The promo locks scrolling while open; its close button's handler is
# stood in for by one that removes it and unlocks the page, as the site does.
DIALOGS_MARKUP = """
<div data-testid="content-dialog-container" class="content-dialog_core-content-dialog-container__9wowY">
  <div class="base-modal_core-modal-overlay__3xe0o base-modal_show__ZUN3e"></div>
  <div id="_r_0_" class="base-modal_core-base-modal__xMRnF promo-modal_promo-modal__a_5FU"
       aria-modal="true" role="dialog" tabindex="-1" aria-labelledby="_r_1_">
    <div class="base-modal_core-modal-header__cwj5a"><h2 id="_r_1_">What's new</h2></div>
    <button class="base-modal_core-dismiss-button__VRetb" aria-label="Close" type="button"
            onclick="this.closest('[role=dialog]').remove(); document.body.style.overflow = '';">X</button>
  </div>
</div>
<div role="dialog" class="drawer ng-tns-c2310590361-1" aria-modal="false">
  <button aria-label="Close" onclick="window.cartCloses = (window.cartCloses || 0) + 1;">Close cart</button>
</div>
<script>document.body.style.overflow = 'hidden';</script>
"""


def test_the_whats_new_dialog_is_closed_and_the_page_can_scroll_again(
    saved_page, selenium_driver, monkeypatch
):
    # GIVEN: a page under the "What's new" dialog, with scrolling locked
    monkeypatch.setattr(web_driver.time, "sleep", lambda _: None)
    browser = saved_page(DIALOGS_MARKUP)
    reader = tile_reader(selenium_driver)

    # WHEN: dialogs are dismissed
    reader._dismiss_dialogs()

    # THEN: the promo is gone and scrolling is unlocked, and the side cart
    # (not a modal) was left alone
    assert (
        browser.execute_script(
            "return document.querySelectorAll('[aria-modal=\"true\"]').length"
        )
        == 0
    )
    assert browser.execute_script("return document.body.style.overflow") == ""
    assert browser.execute_script("return window.cartCloses || 0") == 0


# ============================================================
# Pagination bar
# ============================================================


def test_page_position_is_read_from_current_pagination_markup(
    saved_page, selenium_driver
):
    # GIVEN: a capture of the current pagination bar ("Page 9 of 14"), whose
    # page-number links follow the indicator
    saved_page(FIXTURE_DIR / "pagination_current.html")

    # WHEN: the page position is read
    position = tile_reader(selenium_driver)._read_page_position()

    # THEN: the indicator alone is read, not the links run into it
    assert position == (9, 14)


def test_page_position_is_read_while_the_bar_is_hidden(saved_page, selenium_driver):
    # GIVEN: the pagination bar, hidden as Selenium saw it under a modal dialog
    browser = saved_page(FIXTURE_DIR / "pagination_current.html")
    browser.execute_script(
        "document.querySelector('nav[aria-label=\"Pagination\"]')"
        ".style.display = 'none';"
    )

    # WHEN: the page position is read
    position = tile_reader(selenium_driver)._read_page_position()

    # THEN: it is still read
    assert position == (9, 14)
