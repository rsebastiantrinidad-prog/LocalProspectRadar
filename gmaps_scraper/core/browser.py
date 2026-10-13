"""Inicialización de Playwright (Chromium) con locale español, headers y stealth opcional."""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from typing import Callable, Iterator, TypeVar

from playwright.sync_api import BrowserContext, Error as PlaywrightError, Page, Route, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from gmaps_scraper.config import (
    ACCEPT_LANGUAGE,
    BLOCKED_RESOURCE_TYPES,
    LOCALE,
    MAX_RETRIES,
    NAVIGATION_TIMEOUT_MS,
    RETRY_BACKOFF_S,
    SELECTOR_TIMEOUT_MS,
    TIMEZONE,
    USER_AGENT,
    VIEWPORT,
)

log = logging.getLogger(__name__)
T = TypeVar("T")


def retry(
    fn: Callable[[], T],
    attempts: int = MAX_RETRIES,
    backoff_s: float = RETRY_BACKOFF_S,
    exceptions: tuple[type[BaseException], ...] = (PlaywrightTimeout, PlaywrightError),
    label: str = "acción",
) -> T:
    """Ejecuta `fn` con reintentos y backoff lineal ante timeouts/errores de Playwright."""
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except exceptions as exc:
            if attempt == attempts:
                raise
            log.debug("%s falló (intento %d/%d): %s", label, attempt, attempts, exc)
            time.sleep(backoff_s * attempt)
    raise AssertionError("unreachable")


def _apply_stealth(context: BrowserContext) -> bool:
    try:  # playwright-stealth >= 2.0
        from playwright_stealth import Stealth

        Stealth().apply_stealth_sync(context)
        return True
    except ImportError:
        pass
    try:  # playwright-stealth 1.x
        from playwright_stealth import stealth_sync

        context.on("page", stealth_sync)
        return True
    except ImportError:
        return False


def _block_heavy_resources(route: Route) -> None:
    if route.request.resource_type in BLOCKED_RESOURCE_TYPES:
        route.abort()
    else:
        route.continue_()


@contextmanager
def launch_browser(headless: bool = True, block_media: bool = True) -> Iterator[Page]:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled", f"--lang={LOCALE}"],
        )
        context = browser.new_context(
            locale=LOCALE,
            timezone_id=TIMEZONE,
            user_agent=USER_AGENT,
            viewport=VIEWPORT,
            extra_http_headers={"Accept-Language": ACCEPT_LANGUAGE},
        )
        context.set_default_timeout(SELECTOR_TIMEOUT_MS)
        context.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)
        if _apply_stealth(context):
            log.info("playwright-stealth activado")
        if block_media:
            context.route("**/*", _block_heavy_resources)
        page = context.new_page()
        try:
            yield page
        finally:
            context.close()
            browser.close()
