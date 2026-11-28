"""CSS selectors for Woolworths product tiles, in both markups the site has used.

- Legacy: each product is a `<wc-product-tile>` web component (content in its
  shadow root), wrapped in a `product-tile_component_product-tile__*` div.
- V2 (seen from 8 Nov 2026): the web component is gone and that div holds the
  product directly, as ordinary elements.

The selectors match either, so the scraper keeps working if the site switches
back or serves both. A legacy wrapper div is left out (`:not(:has(...))`) so a
legacy product is not read twice.
"""

WC_PRODUCT_TILE_SELECTOR = "wc-product-tile"
TILE_SELECTOR = (
    '[class*="product-tile_component_product-tile__"]'
    f":not(:has({WC_PRODUCT_TILE_SELECTOR}))"
)

# The product grid. The page also has "Most Popular" carousels of unrelated tiles
# (class horizontal-mode_component_*) that are not part of the category's results.
PRODUCT_GRID_SELECTOR = '[class*="grid-mode_component_grid-collection-container"]'

# Every product tile on the page, carousels included.
PRODUCT_TILE_SELECTOR = f"{WC_PRODUCT_TILE_SELECTOR}, {TILE_SELECTOR}"

# Only the tiles in the product grid.
PRODUCT_GRID_TILE_SELECTOR = (
    f"{PRODUCT_GRID_SELECTOR} {WC_PRODUCT_TILE_SELECTOR}, "
    f"{PRODUCT_GRID_SELECTOR} {TILE_SELECTOR}"
)
