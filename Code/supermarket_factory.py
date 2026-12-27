from __future__ import annotations

from Code.coles import Coles
from Code.coles_web_driver import ColesWebDriver
from Code.contracts import (
    ISuperMarket,
    IWebDriver,
    Supermarket,
)
from Code.file_handler import IFileHandler
from Code.logger import ILogger
from Code.product_parser import IProductParser
from Code.web_driver import WebDriver
from Code.woolworths import Woolworths
from Code.woolworths_web_driver import WoolworthsWebDriver

__all__ = [
    "ISuperMarket",
    "Supermarket",
    "resolve_supermarket",
    "supermarket_factory",
    "web_driver_class_for",
]


def resolve_supermarket(supermarket: str | Supermarket | None) -> Supermarket:
    if supermarket is None:
        return Supermarket.WOOLWORTHS

    if isinstance(supermarket, Supermarket):
        return supermarket

    normalized = supermarket.strip().lower()
    if not normalized:
        return Supermarket.WOOLWORTHS

    for candidate in Supermarket:
        if normalized in (candidate.value.lower(), candidate.name.lower()):
            return candidate

    raise ValueError(f"Unsupported supermarket '{supermarket}'")


SUPERMARKET_REGISTRY = {
    Supermarket.WOOLWORTHS: Woolworths,
    Supermarket.COLES: Coles,
}

WEB_DRIVER_REGISTRY: dict[Supermarket, type[WebDriver]] = {
    Supermarket.WOOLWORTHS: WoolworthsWebDriver,
    Supermarket.COLES: ColesWebDriver,
}


def web_driver_class_for(supermarket: Supermarket) -> type[WebDriver]:
    """Return the browser driver that can read this supermarket's pages."""
    try:
        return WEB_DRIVER_REGISTRY[supermarket]
    except KeyError as exc:
        raise ValueError(
            f"No web driver registered for supermarket '{supermarket.value}'"
        ) from exc


def supermarket_factory(
    supermarket: str | Supermarket | None,
    file_handler: IFileHandler,
    logger: ILogger,
    web_driver: IWebDriver,
    product_parser: IProductParser,
) -> ISuperMarket:
    supermarket_key = resolve_supermarket(supermarket)

    try:
        supermarket_adapter = SUPERMARKET_REGISTRY[supermarket_key]
    except KeyError as exc:
        raise ValueError(
            f"No adapter registered for supermarket '{supermarket_key.value}'"
        ) from exc

    return supermarket_adapter(file_handler, logger, web_driver, product_parser)
