from abc import ABC, abstractmethod
from enum import Enum
from typing import (
    Any,
    Callable,
    Iterable,
    Mapping,
    NotRequired,
    Protocol,
    Sequence,
    TypedDict,
)


class Supermarket(Enum):
    WOOLWORTHS = "woolworths"
    COLES = "coles"


class ListSize(Enum):
    TESTING = 1
    SHORT = 2
    MEDIUM = 3
    LONG = 4
    FULL = 5


class LoggingLevel(Enum):
    DEBUG = 1
    INFO = 2
    WARNING = 3
    ERROR = 4


class SiteBlockedError(Exception):
    """The supermarket refused to serve us a page.

    Not a flaky page: it is never retried, and it ends the whole run, because
    asking again would only repeat a request the site has already turned down.
    """


class WebsiteCategory(TypedDict):
    name: str
    href: str


class IncompleteProductItem(TypedDict):
    name: str
    missing: list[str]


class TilePayload(TypedDict):
    """What the web driver reads from one product tile; the supermarket adapter
    turns it into a row (text gives the fields, urls can give the product id)."""

    text: str
    urls: list[str]


class ProductsData(TypedDict):
    products: list[list[str]]
    incomplete_items: list[IncompleteProductItem]


ProductsCallbackResult = ProductsData | list[list[str]]


class ProductsCallback(Protocol):
    def __call__(
        self, products: Sequence[Mapping[str, object]], *, page_number: int
    ) -> ProductsCallbackResult: ...


class PageStats(TypedDict):
    page: int
    product_tiles: int
    extraction_failures: int
    scraped: int
    incomplete: int


class ProductsPageResult(TypedDict):
    products: list[list[str]]
    incomplete_items: list[IncompleteProductItem]
    page_stats: list[PageStats]
    # Set when pagination stopped on an error; the pages read before it are
    # still returned so the caller can keep them.
    error: NotRequired[str | None]
    # Driver restarts used recovering from crashes and timeouts.
    retries: NotRequired[int]


class CategoryStatus(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"


# Receives the new rows from each page as soon as that page has been read.
RowSink = Callable[[list[list[str]]], None]


class CategoryData(TypedDict):
    category: str
    total: int
    products: list[list[str]]
    incomplete_items: list[IncompleteProductItem]
    scraped: int
    incomplete: int
    # Absent on payloads from older adapters; treated as COMPLETE.
    status: NotRequired[CategoryStatus]
    error: NotRequired[str | None]
    pages_committed: NotRequired[int]
    rows_stored: NotRequired[int]
    # True when `total` is Woolworths' 10,000-result cap rather than a real count.
    total_capped: NotRequired[bool]
    # Driver restarts used recovering from crashes and timeouts.
    retries: NotRequired[int]


class ProductParseResult(TypedDict):
    name: str
    price: str
    unit_price: str
    promotion: str
    missing_fields: list[str]


class CategoryCount(TypedDict):
    name: str
    count: int


class ListProductTotals(TypedDict):
    testing: int
    short: int
    medium: int
    long: int
    full: int


class CategoryListCache(TypedDict, total=False):
    testing: list[str]
    short: list[str]
    medium: list[str]
    long: list[str]
    full: list[str]
    supermarket_categories: list[str]
    list_product_totals: ListProductTotals
    category_product_totals: dict[str, int]


class ICategoryListService(ABC):
    @abstractmethod
    def load(self) -> CategoryListCache | None:
        pass

    @abstractmethod
    def save(
        self, category_lists: CategoryListCache, category_names: list[str]
    ) -> None:
        pass

    @abstractmethod
    def refresh(self, category_counts: list[CategoryCount]) -> CategoryListCache:
        pass

    @abstractmethod
    def select(
        self, category_lists: CategoryListCache, list_size: ListSize
    ) -> list[str]:
        pass

    @abstractmethod
    def load_cached_lists(self) -> CategoryListCache:
        pass


class ILogger(ABC):
    @abstractmethod
    def __init__(self, logging_level: LoggingLevel):
        pass

    @abstractmethod
    def debug(self, message: str) -> None:
        pass

    @abstractmethod
    def log(self, message: str) -> None:
        pass

    @abstractmethod
    def warning(self, message: str) -> None:
        pass

    @abstractmethod
    def error(self, e: str) -> None:
        pass


class IFileHandler(ABC):
    @abstractmethod
    def __init__(
        self, file_name: str, file_path: str, header: Sequence[str], logger: ILogger
    ):
        pass

    @abstractmethod
    def store_data(self, data: Iterable[Iterable[Any]]) -> None:
        pass

    def write_status(self, category: str, status: dict[str, Any]) -> None:
        """Record how a category finished. Optional; the default does nothing."""


class IProductParser(ABC):
    @abstractmethod
    def parse(self, text: object | None) -> ProductParseResult:
        pass


class IWebDriver(ABC):
    @abstractmethod
    def get_page(self, url: str) -> None:
        pass

    @abstractmethod
    def get_products(
        self,
        _callback: ProductsCallback | None = None,
        category_name: str | None = None,
    ) -> ProductsPageResult:
        pass

    @abstractmethod
    def quit(self) -> None:
        pass

    @abstractmethod
    def execute_script(self, script: str, *args) -> Any:
        pass

    @abstractmethod
    def reload_page(self) -> None:
        pass

    @abstractmethod
    def get_category_total_items(self) -> int | None:
        pass


class ISuperMarket(ABC):
    """Contract for supermarket-specific adapter implementations.

    Ownership:
    - Supermarket adapters own supermarket-specific navigation, payload
      extraction, and translation into Boxaroo category/product structures.
    """

    @abstractmethod
    def get_categories(
        self,
        list_size: ListSize = ListSize.FULL,
        refresh_category_lists: bool = False,
        category: str | None = None,
    ) -> list[str]:
        """Return the category names selected for the current run."""
        pass

    @abstractmethod
    def get_category_data(
        self, category_name: str, on_rows: RowSink | None = None
    ) -> CategoryData:
        """Return normalized data for one category scrape attempt.

        When on_rows is given, each page's new rows are passed to it as soon as
        the page is read, so data survives a later failure. The returned
        products are the same rows, for counting.
        """
        pass
