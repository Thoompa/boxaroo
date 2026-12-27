from collections.abc import Mapping
import re

from Code.category_data_normaliser import CategoryDataNormaliser
from Code.logger import ILogger
from Code.product_parser import IProductParser
from Code.web_driver import IWebDriver

# The stockcode is in the product link (/shop/productdetails/<stockcode>/<slug>)
# and in the image URL (/images/<n>/<stockcode>.jpg).
SKU_PATTERN = re.compile(r"/productdetails/(\d+)|/images/\d+/(\d+)\.")


class WoolworthsCategoryDataNormaliser(CategoryDataNormaliser):
    """Normalises Woolworths category page payloads into Boxaroo contracts."""

    supermarket_name = "Woolworths"
    # Below this, "page data" is noise from a page that hasn't finished
    # loading rather than a real count (observed as low as 0-20).
    MIN_TRUSTED_TOTAL = 50
    # Woolworths caps a category listing at this many results.
    CATEGORY_RESULT_CAP = 10000

    def __init__(
        self,
        logger: ILogger,
        web_driver: IWebDriver,
        product_parser: IProductParser,
        browse_url: str,
    ):
        super().__init__(logger, web_driver, browse_url)
        self.product_parser = product_parser

    def _extract_sku(self, urls: list[str]) -> str:
        for url in urls:
            match = SKU_PATTERN.search(url)
            if match:
                return match.group(1) or match.group(2)
        return ""

    def _parse_payload(
        self, payload: Mapping[str, object]
    ) -> tuple[list[str], list[str]]:
        if isinstance(payload, str):
            payload = {"text": payload, "urls": []}
        sku = self._extract_sku(payload["urls"])
        parsed_product = self.product_parser.parse(payload["text"])

        price = parsed_product["price"]
        unit_price = parsed_product["unit_price"]
        missing_fields = list(parsed_product["missing_fields"])
        if not sku:
            missing_fields.append("sku")

        if not price and unit_price:
            price = unit_price

        row = [
            parsed_product["name"],
            price,
            unit_price,
            parsed_product["promotion"],
            sku,
        ]
        return row, missing_fields
