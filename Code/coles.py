"""Coles supermarket adapter.

Ownership:
- Own Coles-specific URLs, category discovery and translation of the data in
  Coles pages into Boxaroo data structures.
- Refuse to run for a location it can't select, rather than record prices for
  the wrong one.
"""

import os

from Code.category_list_service import CategoryListService
from Code.coles_category_data_normaliser import ColesCategoryDataNormaliser
from Code.coles_category_source import ColesCategorySource
from Code.coles_config import load_coles_postcode
from Code.contracts import CategoryData, ISuperMarket, ListSize, RowSink
from Code.file_handler import IFileHandler
from Code.logger import ILogger
from Code.product_parser import IProductParser
from Code.web_driver import IWebDriver


class Coles(ISuperMarket):
    """Supermarket adapter for Coles category scraping and normalization."""

    def __init__(
        self,
        file_handler: IFileHandler,
        logger: ILogger,
        web_driver: IWebDriver,
        product_parser: IProductParser,
    ):
        # The product parser reads tile text; Coles pages hold structured data,
        # so it is accepted (every adapter is built the same way) but not used.
        postcode = load_coles_postcode()
        if postcode:
            raise ValueError(
                f"Config/coles.json asks for prices in postcode {postcode}, but "
                "choosing a location is not supported yet. Leave postcode empty "
                "to record the site's default location."
            )
        self.file_handler = file_handler
        self.logger = logger
        self.driver = web_driver
        self.base_url = "https://www.coles.com.au"
        self.url = "https://www.coles.com.au/browse/"
        self.category_list_service = CategoryListService(
            os.path.join("Data", "category_lists", "coles-category-lists.json"),
            self.logger,
        )
        self.category_source = ColesCategorySource(
            logger=self.logger,
            web_driver=self.driver,
            category_list_service=self.category_list_service,
            base_url=self.base_url,
            browse_url=self.url,
        )
        self.category_data_normaliser = ColesCategoryDataNormaliser(
            logger=self.logger,
            web_driver=self.driver,
            browse_url=self.url,
        )

    def get_categories(
        self,
        list_size: ListSize = ListSize.FULL,
        refresh_category_lists: bool = False,
        category: str | None = None,
    ) -> list[str]:
        return self.category_source.get_categories(
            list_size=list_size,
            refresh_category_lists=refresh_category_lists,
            category=category,
        )

    def get_category_data(
        self, category_name: str, on_rows: RowSink | None = None
    ) -> CategoryData:
        return self.category_data_normaliser.get_category_data(
            category_name, on_rows=on_rows
        )
