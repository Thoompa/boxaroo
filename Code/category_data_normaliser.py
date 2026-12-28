from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from time import perf_counter

from Code.contracts import (
    CategoryData,
    CategoryStatus,
    IncompleteProductItem,
    ProductsData,
    RowSink,
    SiteBlockedError,
)
from Code.logger import ILogger
from Code.web_driver import IWebDriver


class CategoryDataNormaliser(ABC):
    """Turns one category's scraped pages into Boxaroo rows and an outcome.

    The flow is the same for every supermarket: read the expected total, save
    each page's new rows as it is read, then judge whether the category is
    complete. A subclass says how one product's payload becomes a row, and how
    far the site's own total can be trusted.
    """

    supermarket_name = ""
    # A category is partial when at least this share of the total is missing.
    GAP_WARNING_THRESHOLD = 0.5
    # A smaller total than this is treated as unknown.
    MIN_TRUSTED_TOTAL = 1
    # The most results the site will list, when it has such a cap; at this exact
    # value the total is a cap, not a count of what the category holds.
    CATEGORY_RESULT_CAP: int | None = None

    def __init__(self, logger: ILogger, web_driver: IWebDriver, browse_url: str):
        self.logger = logger
        self.web_driver = web_driver
        self.browse_url = browse_url

    @abstractmethod
    def _parse_payload(
        self, payload: Mapping[str, object]
    ) -> tuple[list[str], list[str]]:
        """Return a product's row (in CSV column order) and its missing fields."""

    def _row_key(self, row: Sequence[str]) -> tuple[str, ...]:
        """What makes a row a repeat of one already saved: by default, all of it."""
        return tuple(row)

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
                key = self._row_key(row)
                if key in seen_rows:
                    continue
                seen_rows.add(key)
                new_rows.append(row)
            if new_rows and on_rows is not None:
                on_rows(new_rows)
            stored_rows.extend(new_rows)
            return new_rows

        def commit_page(
            payloads: Sequence[Mapping[str, object]], page_number: int | None = None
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
                    f"{category_name} total count is {self.supermarket_name}' "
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
        except SiteBlockedError:
            # Ends the run, not just this category; rows already read are saved.
            raise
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

        Returns (total, is_capped). A total below MIN_TRUSTED_TOTAL comes back
        as None, same as a missing total. Exactly CATEGORY_RESULT_CAP is a real count but
        caps out what the site will report, so it can't be compared against
        scraped_count to judge completeness.
        """
        if raw_total is None or raw_total < self.MIN_TRUSTED_TOTAL:
            return None, False
        return raw_total, raw_total == self.CATEGORY_RESULT_CAP

    def _get_products_data(
        self, products: Sequence[Mapping[str, object]], page_number: int | None = None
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
                row, missing_fields = self._parse_payload(payload)
                product_name = row[0]

                # A row holding nothing but an id is not a product
                if any(row[:-1]):
                    products_data.append(row)
                    self.logger.debug(f"Parsed product {i}: {row}")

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
            key = self._row_key(product)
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
