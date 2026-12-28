import time

from Code.category_source import CategorySource
from Code.contracts import WebsiteCategory


class WoolworthsCategorySource(CategorySource):
    """Finds Woolworths' categories in the site's browse menu."""

    supermarket_name = "Woolworths"

    def _get_supermarket_categories(self) -> list[WebsiteCategory]:
        self.web_driver.get_page(self.base_url)

        open_menu_script = """
        try {
            function normText(el) {
                return ((el && (el.innerText || el.textContent || el.getAttribute('aria-label'))) || '')
                    .toLowerCase()
                    .trim();
            }

            var controls = Array.from(document.querySelectorAll('button, a, [role="button"], [aria-label]'));
            var browseControl = controls.find(function (el) {
                var t = normText(el);
                return t === 'browse products' || t.indexOf('browse products') !== -1;
            });

            if (browseControl && typeof browseControl.click === 'function') {
                browseControl.click();
                return true;
            }

            return false;
        } catch (e) {
            return false;
        }
        """

        extract_menu_categories_script = """
        try {
            // Try the known menu link selectors in order (most recent markup first)
            // and use the first one that matches, so older markup keeps working.
            var selectors = [
                'a[href^="/shop/browse/"]',
                'a.item[href^="/shop/browse/"]',
                'a.item.ng-star-inserted[href^="/shop/browse/"]'
            ];
            var links = [];
            for (var s = 0; s < selectors.length; s++) {
                links = document.querySelectorAll(selectors[s]);
                if (links.length > 0) {
                    break;
                }
            }
            var seen = {};
            var categories = [];
            for (var i = 0; i < links.length; i++) {
                var href = links[i].getAttribute('href') || '';
                if (!href) {
                    continue;
                }

                var path = href.split('?')[0].split('#')[0];
                if (path.endsWith('/')) {
                    path = path.slice(0, -1);
                }

                var name = path.split('/').pop();
                if (!name || seen[name]) {
                    continue;
                }

                seen[name] = true;
                categories.push({ name: name, href: href });
            }
            return categories;
        } catch (e) {
            return [];
        }
        """

        self.web_driver.execute_script(open_menu_script)

        categories = []
        for _ in range(6):
            categories = self.web_driver.execute_script(extract_menu_categories_script)
            if isinstance(categories, list) and len(categories) > 0:
                break
            time.sleep(0.5)

        if not isinstance(categories, list):
            return []

        clean: list[WebsiteCategory] = []
        for item in categories:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            href = item.get("href")
            if isinstance(name, str) and name.strip() and isinstance(href, str):
                if href.startswith("/"):
                    href = self.base_url.rstrip("/") + href
                clean.append({"name": name.strip(), "href": href})
        return clean
