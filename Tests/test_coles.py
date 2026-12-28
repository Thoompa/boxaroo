"""Coles rows, settings and wiring. Reading real pages is in
test_coles_saved_pages.py."""

import json

import pytest
from selenium.webdriver.chrome.options import Options

import Code.coles.adapter as coles_module
from Code.coles.adapter import Coles
from Code.coles.category_data_normaliser import ColesCategoryDataNormaliser
from Code.coles.config import load_coles_postcode
from Code.coles.web_driver import ColesWebDriver
from Code.contracts import CategoryStatus, Supermarket
from Code.supermarket_factory import supermarket_factory, web_driver_class_for
from Tests.test_helpers import (
    DummyFileHandler,
    DummyLogger,
    DummyPagedWebDriver,
    DummyProductParser,
    DummyWebDriver,
)


def make_product(**overrides):
    """A Coles product as the web driver hands it over."""
    return {
        "id": 1597180,
        "brand": "Coles",
        "name": "White Dinner Rolls 6 Pack",
        "size": "220g",
        "price": 2.6,
        "was_price": 0,
        "unit_price": "$1.18/ 100g",
        "save_statement": None,
        "offer": None,
        **overrides,
    }


def make_normaliser(web_driver=None):
    return ColesCategoryDataNormaliser(
        logger=DummyLogger(),
        web_driver=web_driver or DummyWebDriver(),
        browse_url="https://shop.test/browse/",
    )


# ============================================================
# Products to rows
# ============================================================


@pytest.mark.parametrize(
    "product, expected_promotion",
    [
        ({}, ""),
        (
            {"save_statement": "save $0.30", "was_price": 2.9},
            "Save $0.30; Was $2.90",
        ),
        ({"offer": "Pick any 2 for $5.60"}, "Pick any 2 for $5.60"),
        (
            {
                "offer": "Pick any 2 for $4",
                "save_statement": "save $0.30",
                "was_price": 2.9,
            },
            "Pick any 2 for $4; Save $0.30; Was $2.90",
        ),
    ],
)
def test_every_offer_on_a_product_is_kept(product, expected_promotion):
    # GIVEN: a product with none, one or several offers

    # WHEN: the product is turned into a row
    row, missing = make_normaliser()._parse_payload(make_product(**product))

    # THEN: all of its offers are in the promotion column
    assert row == [
        "Coles White Dinner Rolls 6 Pack | 220g",
        "$2.60",
        "$1.18 / 100G",
        expected_promotion,
        "1597180",
    ]
    assert missing == []


@pytest.mark.parametrize("price", [None, 0])
def test_a_product_without_a_price_is_not_recorded_as_free(price):
    # GIVEN: a product the site gives no price for
    product = make_product(price=price, unit_price=None)

    # WHEN: the product is turned into a row
    row, missing = make_normaliser()._parse_payload(product)

    # THEN: the price is blank and reported as missing
    assert row[1:3] == ["", ""]
    assert missing == ["price", "unit_price"]


def test_a_product_without_brand_or_size_keeps_a_clean_name():
    # GIVEN: a product with only a name
    product = make_product(brand=None, size="")

    # WHEN: the product is turned into a row
    row, _ = make_normaliser()._parse_payload(product)

    # THEN: the name has no stray separators
    assert row[0] == "White Dinner Rolls 6 Pack"


def test_an_unfamiliar_unit_price_is_kept_as_shown():
    # GIVEN: a unit price in a form not seen before
    product = make_product(unit_price="from $2 per serve")

    # WHEN: the product is turned into a row
    row, _ = make_normaliser()._parse_payload(product)

    # THEN: it is stored unchanged
    assert row[2] == "from $2 per serve"


# ============================================================
# Completeness
# ============================================================


@pytest.mark.parametrize(
    "scraped, expected_status",
    [(19, CategoryStatus.COMPLETE), (17, CategoryStatus.PARTIAL)],
)
def test_a_category_short_of_the_sites_total_is_partial(scraped, expected_status):
    # GIVEN: a category the site says holds 20 products
    web_driver = DummyPagedWebDriver(pages=[[make_product(id=i) for i in range(1, 21)]])
    web_driver.pages[0] = web_driver.pages[0][:scraped]
    web_driver.category_total_items = 20

    # WHEN: the category is scraped but some products are not found
    data = make_normaliser(web_driver).get_category_data("bakery")

    # THEN: a tenth or more missing marks the category as partial
    assert data["status"] == expected_status
    assert data["total"] == 20


# ============================================================
# Settings
# ============================================================


@pytest.mark.parametrize("postcode", ["", "3000"])
def test_the_devices_own_postcode_setting_is_used(tmp_path, postcode):
    # GIVEN: a tracked template, and a settings file on this device
    template = tmp_path / "coles.example.json"
    template.write_text('{"postcode": "0800"}')
    local = tmp_path / "coles.json"
    local.write_text(json.dumps({"postcode": postcode}))

    # WHEN: the postcode is loaded
    loaded = load_coles_postcode(str(local), str(template))

    # THEN: the device's own setting wins
    assert loaded == postcode


def test_the_tracked_template_uses_the_default_location(tmp_path):
    # GIVEN: a device without its own settings file

    # WHEN: the postcode is loaded
    loaded = load_coles_postcode(config_path=str(tmp_path / "missing.json"))

    # THEN: no postcode is set
    assert loaded == ""


@pytest.mark.parametrize(
    "content", ["", "{}", "[]", '{"postcode": 3000}', '{"postcode": "300"}']
)
def test_an_unusable_settings_file_is_an_error(tmp_path, content):
    # GIVEN: a settings file with a mistake in it
    config = tmp_path / "coles.json"
    config.write_text(content)

    # WHEN: the postcode is loaded
    # THEN: the mistake is reported instead of falling back to another location
    with pytest.raises(ValueError, match="coles.json"):
        load_coles_postcode(str(config))


def test_a_postcode_is_refused_until_it_is_supported(monkeypatch):
    # GIVEN: a postcode in the settings
    monkeypatch.setattr(coles_module, "load_coles_postcode", lambda: "2000")
    web_driver = DummyWebDriver()

    # WHEN: a Coles run is set up
    # THEN: it stops before recording another location's prices
    with pytest.raises(ValueError, match="2000.*not supported yet"):
        Coles(DummyFileHandler(), DummyLogger(), web_driver, DummyProductParser())
    assert web_driver.called == []


# ============================================================
# Wiring
# ============================================================


def test_coles_runs_with_its_own_adapter_and_browser():
    # GIVEN: Coles as the chosen supermarket

    # WHEN: its adapter and web driver are looked up
    adapter = supermarket_factory(
        "coles",
        DummyFileHandler(),
        DummyLogger(),
        DummyWebDriver(),
        DummyProductParser(),
    )
    driver_class = web_driver_class_for(Supermarket.COLES)

    # THEN: neither is the Woolworths one
    assert isinstance(adapter, Coles)
    assert driver_class is ColesWebDriver


@pytest.mark.parametrize("headless", [True, False])
def test_pictures_are_loaded_only_when_someone_can_see_them(headless):
    # GIVEN: a Coles browser that is either visible or not
    browser = object.__new__(ColesWebDriver)
    browser.headless = headless
    options = Options()

    # WHEN: its Chrome options are chosen
    browser._add_site_options(options)

    # THEN: pictures are skipped, unless a person may need them for a bot check
    skipped = "prefs" in options.experimental_options
    assert skipped is headless
