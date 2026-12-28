from Code.category_source import CategorySource
from Code.contracts import ListSize, WebsiteCategory

# Every category page embeds the full category tree with product counts, so one
# page is enough to find them all. Any category would do.
DISCOVERY_CATEGORY = "bakery"

# The top-level categories, or [] when the page has no category tree. Coles' own
# exclusions (tobacco) are left out, and so are seasonal groupings such as
# "Bonus Credit Products", which only repeat products from other categories.
CATEGORIES_SCRIPT = """
var node = document.getElementById('__NEXT_DATA__');
if (!node) { return []; }
var pageProps = ((JSON.parse(node.textContent).props || {}).pageProps) || {};
var api = (pageProps.initialState || {}).digitalGraphQLApi || {};
var queries = api.queries || {};
var key = Object.keys(queries).find(function (name) {
    return name.indexOf('GetProductCategories') === 0;
});
var tree = key && queries[key].data && queries[key].data.productCategories;
if (!tree || !Array.isArray(tree.catalogGroupView)) { return []; }
var excluded = tree.excludedCategoryIds || [];
return tree.catalogGroupView.filter(function (category) {
    return category.seoToken
        && category.subType !== 'SEASONAL'
        && excluded.indexOf(category.id) === -1;
}).map(function (category) {
    return { name: category.seoToken, count: category.productCount };
});
"""


class ColesCategorySource(CategorySource):
    """Finds Coles' categories, and their sizes, in one page load."""

    supermarket_name = "Coles"
    # Product counts from the latest discovery, by category name.
    _product_counts: dict[str, int] = {}

    def get_categories(
        self,
        list_size: ListSize,
        refresh_category_lists: bool = False,
        category: str | None = None,
        **kwargs,
    ) -> list[str]:
        # The batch script starts one process per category, so checking a name
        # the cache already knows would add a page load to every one of them.
        if category is not None and not refresh_category_lists:
            cached = self.category_list_service.load() or {}
            for name in cached.get("full", []):
                if name.lower() == category.strip().lower():
                    return [name]
        return super().get_categories(
            list_size,
            refresh_category_lists=refresh_category_lists,
            category=category,
            **kwargs,
        )

    def _get_supermarket_categories(self) -> list[WebsiteCategory]:
        self.web_driver.get_page(self.browse_url + DISCOVERY_CATEGORY)
        found = self.web_driver.execute_script(CATEGORIES_SCRIPT)
        if not isinstance(found, list):
            return []
        self._product_counts = {item["name"]: item["count"] for item in found}
        return [
            {"name": name, "href": self.browse_url + name}
            for name in self._product_counts
        ]

    def _count_category_products(self, name: str) -> int | None:
        return self._product_counts.get(name)
