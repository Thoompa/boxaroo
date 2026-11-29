from Code.contracts import (
    CategoryData,
    CategoryStatus,
    IncompleteProductItem,
    ProductsData,
    RowSink,
    TilePayload,
)
from Code.logger import ILogger
from Code.product_parser import IProductParser
from Code.web_driver import IWebDriver
import re
from time import perf_counter

# The stockcode is in the product link (/shop/productdetails/<stockcode>/<slug>)
# and in the image URL (/images/<n>/<stockcode>.jpg).
SKU_PATTERN = re.compile(r"/productdetails/(\d+)|/images/\d+/(\d+)\.")


class WoolworthsCategoryDataNormaliser:
    """Normalises Woolworths category page payloads into Boxaroo contracts."""

    GAP_WARNING_THRESHOLD = 0.5
    # Below this, "page data" is noise from a page that hasn't finished
    # loading rather than a real count (observed as low as 0-20).
    MIN_TRUSTED_TOTAL = 50
    # Woolworths caps a category listing at this many results; at this exact
    # value the total is a cap, not a count of what the category holds.
    CATEGORY_RESULT_CAP = 10000

    def __init__(
        self,
        logger: ILogger,
        web_driver: IWebDriver,
        product_parser: IProductParser,
        browse_url: str,
    ):
        self.logger = logger
        self.web_driver = web_driver
        self.product_parser = product_parser
        self.browse_url = browse_url

    def get_category_data(
        self, category_name: str, on_rows: RowSink | None = None
    ) -> CategoryData:
        url = self.browse_url + category_name
        start_time = perf_counter()

        # Rows already handed on, kept outside the try so a failure part-way
        # through still reports what was saved.
        seen_rows: set[tuple[str, ...]] = set()
        stored_rows: list[list[str]] = []

        def remember(rows: list[list[str]]) -> list[list[str]]:
            """Pass rows not seen before to the sink and keep them."""
            new_rows: list[list[str]] = []
            for row in rows:
                key = tuple(row)
                if key in seen_rows:
                    continue
                seen_rows.add(key)
                new_rows.append(row)
            if new_rows and on_rows is not None:
                on_rows(new_rows)
            stored_rows.extend(new_rows)
            return new_rows

        def commit_page(
            payloads: list[TilePayload], page_number: int | None = None
        ) -> ProductsData:
            """Parse one page's tiles and hand its new rows to the sink.

            Passed to the web driver as its per-page callback, so each page
            is saved as it is read rather than only once the category ends.
            """
            page = self._get_products_data(payloads, page_number=page_number)
            if isinstance(page, list):
                return {"products": remember(page), "incomplete_items": []}
            return {
                "products": remember(page["products"]),
                "incomplete_items": page["incomplete_items"],
            }

        try:
            self.logger.log(
                "Getting page data for {0} - {1}".format(category_name, url)
            )
            self.web_driver.get_page(url)

            raw_total = self.web_driver.get_category_total_items()
            self.logger.log(
                f"{category_name} total count (page data): {raw_total if raw_total is not None else 'unknown'}"
            )
            category_total, total_capped = self._sanitize_expected_total(raw_total)
            if raw_total is not None and category_total is None:
                self.logger.warning(
                    f"{category_name} total count {raw_total} is below the trusted "
                    f"minimum ({self.MIN_TRUSTED_TOTAL}); treating as unknown"
                )
            elif total_capped:
                self.logger.log(
                    f"{category_name} total count is Woolworths' "
                    f"{self.CATEGORY_RESULT_CAP} result cap, not a real count; "
                    "skipping scrape-gap check"
                )

            data_result = self.web_driver.get_products(
                commit_page, category_name=category_name
            )
            incomplete_items = (
                data_result.get("incomplete_items", [])
                if isinstance(data_result, dict)
                else []
            )
            page_stats = (
                data_result.get("page_stats", [])
                if isinstance(data_result, dict)
                else []
            )
            error = data_result.get("error") if isinstance(data_result, dict) else None

            # A driver that did not stream through the callback still returns
            # its rows; make sure none of them miss the sink.
            if isinstance(data_result, dict):
                remember(data_result.get("products", []))
            elif isinstance(data_result, list):
                remember(data_result)

            products = self._dedupe_products(stored_rows)
            incomplete_items = self._dedupe_incomplete_items(incomplete_items)

            for page_info in page_stats:
                self.logger.log(
                    f"Category {category_name} - page {page_info.get('page')} : "
                    f"tiles={page_info.get('product_tiles')} scraped={page_info.get('scraped')} "
                    f"incomplete={page_info.get('incomplete')}"
                )
                self.logger.log(
                    f"Category {category_name} - page {page_info.get('page')} extraction_failures="
                    f"{page_info.get('extraction_failures', 0)}"
                )

            scraped_count = len(products)
            incomplete_count = len(incomplete_items)
            if category_total is None:
                category_total = scraped_count

            self.logger.log(
                f"Category {category_name}: expected {category_total}, scraped {scraped_count}, incomplete {incomplete_count}"
            )

            elapsed_seconds = perf_counter() - start_time
            self.logger.log(
                f"Category {category_name} summary: found={category_total} scraped={scraped_count} "
                f"incomplete={incomplete_count} took={elapsed_seconds:.2f}s"
            )

            if category_total > 0 and not total_capped:
                gap_ratio = (category_total - scraped_count) / category_total
                if gap_ratio >= self.GAP_WARNING_THRESHOLD:
                    self.logger.warning(
                        f"Category {category_name} scrape gap warning: found={category_total} scraped={scraped_count} "
                        f"gap={gap_ratio:.2%}"
                    )
                    if not error:
                        error = (
                            f"scrape gap: found={category_total} "
                            f"scraped={scraped_count}"
                        )

            for item in incomplete_items:
                self.logger.log(
                    f"Incomplete product: name='{item.get('name', '[unknown]')}', missing={item.get('missing', [])}"
                )

            if not products:
                status = CategoryStatus.FAILED
                error = error or "no products scraped"
            elif error:
                status = CategoryStatus.PARTIAL
            else:
                status = CategoryStatus.COMPLETE

            return {
                "category": category_name,
                "total": category_total,
                "products": products,
                "incomplete_items": incomplete_items,
                "scraped": scraped_count,
                "incomplete": incomplete_count,
                "status": status,
                "error": error,
                "pages_committed": len(page_stats),
                "rows_stored": scraped_count,
                "total_capped": total_capped,
                "retries": (
                    data_result.get("retries", 0)
                    if isinstance(data_result, dict)
                    else 0
                ),
            }
        except Exception as e:
            msg = getattr(e, "msg", None) or str(e) or repr(e)
            self.logger.error(f"{type(e).__name__}: {msg}")
            return {
                "category": category_name,
                "total": 0,
                "products": list(stored_rows),
                "incomplete_items": [],
                "scraped": len(stored_rows),
                "incomplete": 0,
                "status": (
                    CategoryStatus.PARTIAL if stored_rows else CategoryStatus.FAILED
                ),
                "error": f"{type(e).__name__}: {msg}",
                "pages_committed": 0,
                "rows_stored": len(stored_rows),
                "total_capped": False,
            }

    def _sanitize_expected_total(
        self, raw_total: int | None
    ) -> tuple[int | None, bool]:
        """Judge whether a "page data" total is trustworthy.

        Returns (total, is_capped). A total below MIN_TRUSTED_TOTAL is noise
        from a page that hasn't finished loading and comes back as None, same
        as a missing total. Exactly CATEGORY_RESULT_CAP is a real count but
        caps out what Woolworths will report, so it can't be compared against
        scraped_count to judge completeness.
        """
        if raw_total is None or raw_total < self.MIN_TRUSTED_TOTAL:
            return None, False
        return raw_total, raw_total == self.CATEGORY_RESULT_CAP

    def _extract_sku(self, urls: list[str]) -> str:
        for url in urls:
            match = SKU_PATTERN.search(url)
            if match:
                return match.group(1) or match.group(2)
        return ""

    def _get_products_data(
        self, products: list[TilePayload], page_number: int | None = None
    ) -> ProductsData:
        products_data = []
        incomplete_items = []
        if page_number is not None:
            self.logger.log(
                f"Reading product data for page {page_number} with {len(products)} products"
            )
        else:
            self.logger.log(
                "Reading product data for {0} products".format(len(products))
            )
        self.logger.debug("Reading product data for - {0}".format(products))

        for i, payload in enumerate(products):
            try:
                if isinstance(payload, str):
                    payload = {"text": payload, "urls": []}
                sku = self._extract_sku(payload["urls"])
                parsed_product = self.product_parser.parse(payload["text"])

                product_name = parsed_product["name"]
                price = parsed_product["price"]
                unit_price = parsed_product["unit_price"]
                promotion = parsed_product["promotion"]
                missing_fields = list(parsed_product["missing_fields"])
                if not sku:
                    missing_fields.append("sku")

                if not price and unit_price:
                    price = unit_price

                if any([product_name, price, unit_price, promotion]):
                    products_data.append(
                        [product_name, price, unit_price, promotion, sku]
                    )
                    self.logger.debug(
                        f"Parsed product {i}: {[product_name, price, unit_price, promotion, sku]}"
                    )

                    if missing_fields:
                        item_name = product_name if product_name else "[unknown]"
                        incomplete_items.append(
                            {"name": item_name, "missing": missing_fields}
                        )
                        self.logger.debug(
                            f"Marked incomplete product {i}: {item_name}, missing={missing_fields}"
                        )
                else:
                    self.logger.debug(f"Skipped empty product data at index {i}")

            except Exception as e:
                msg = getattr(e, "msg", None) or str(e) or repr(e)
                self.logger.error(f"{type(e).__name__}: {msg}")
                self.logger.log("Item skipped")

        return {"products": products_data, "incomplete_items": incomplete_items}

    def _dedupe_products(self, products: list[list[str]]) -> list[list[str]]:
        seen: set[tuple[str, ...]] = set()
        deduped: list[list[str]] = []

        for product in products:
            key = tuple(product)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(product)

        return deduped

    def _dedupe_incomplete_items(
        self, incomplete_items: list[IncompleteProductItem]
    ) -> list[IncompleteProductItem]:
        seen: set[tuple[str, tuple[str, ...]]] = set()
        deduped: list[IncompleteProductItem] = []

        for item in incomplete_items:
            name = str(item.get("name", ""))
            missing = item.get("missing", [])
            if not isinstance(missing, list):
                missing = []
            normalised_missing = [str(field) for field in missing]
            normalised_item: IncompleteProductItem = {
                "name": name,
                "missing": normalised_missing,
            }
            missing_key = tuple(normalised_missing)
            key = (name, missing_key)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(normalised_item)

        return deduped
