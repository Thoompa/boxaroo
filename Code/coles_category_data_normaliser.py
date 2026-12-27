import re
from collections.abc import Mapping, Sequence

from Code.category_data_normaliser import CategoryDataNormaliser

# Coles writes "$1.18/ 100g"; rows use the Woolworths form, "$1.18 / 100G", so
# the two supermarkets' files can be compared.
UNIT_PRICE_PATTERN = re.compile(r"^(\$\d[\d,]*(?:\.\d+)?)\s*/\s*(\S.*)$")


class ColesCategoryDataNormaliser(CategoryDataNormaliser):
    """Turns the product data in Coles category pages into Boxaroo rows."""

    supermarket_name = "Coles"
    # Coles' total comes from the same data as the products, so a much smaller
    # shortfall than at Woolworths already means something was missed.
    GAP_WARNING_THRESHOLD = 0.1

    def _row_key(self, row: Sequence[str]) -> tuple[str, ...]:
        # Advertised products count towards the category's total, but one can
        # also be listed again on another page
        sku = row[-1]
        return (sku,) if sku else tuple(row)

    def _parse_payload(
        self, payload: Mapping[str, object]
    ) -> tuple[list[str], list[str]]:
        name = self._format_name(payload)
        price = self._format_price(payload.get("price"))
        unit_price = self._format_unit_price(payload.get("unit_price"))
        promotion = self._format_promotion(payload)
        sku = _text(payload.get("id"))
        missing_fields = [
            field
            for field, value in [
                ("name", name),
                ("price", price),
                ("unit_price", unit_price),
                ("sku", sku),
            ]
            if not value
        ]
        return [name, price, unit_price, promotion, sku], missing_fields

    def _format_name(self, payload: Mapping[str, object]) -> str:
        """Return the name as the site shows it: "Brand Name | Size"."""
        name = _text(payload.get("name"))
        if not name:
            return ""
        title = f"{_text(payload.get('brand'))} {name}".strip()
        size = _text(payload.get("size"))
        return f"{title} | {size}" if size else title

    def _format_price(self, amount: object) -> str:
        # An absent price comes through as 0, never as a free product
        if not isinstance(amount, (int, float)) or amount <= 0:
            return ""
        return f"${amount:.2f}"

    def _format_unit_price(self, value: object) -> str:
        text = _text(value)
        match = UNIT_PRICE_PATTERN.match(text)
        return f"{match.group(1)} / {match.group(2).upper()}" if match else text

    def _format_promotion(self, payload: Mapping[str, object]) -> str:
        """Join every offer on the product, e.g. "Save $0.30; Was $2.90"."""
        save = _text(payload.get("save_statement"))
        was_price = self._format_price(payload.get("was_price"))
        offers = [
            _text(payload.get("offer")),
            save[:1].upper() + save[1:],
            f"Was {was_price}" if was_price else "",
        ]
        return "; ".join(offer for offer in offers if offer)


def _text(value: object) -> str:
    return "" if value is None else " ".join(str(value).split())
