"""Playwright session lifetime and execution of browser actions."""
import logging
from collections.abc import Generator
from contextlib import contextmanager
from urllib.parse import urldefrag, urlsplit

from playwright.sync_api import (Error, Locator, Page, TimeoutError,
                                 sync_playwright)

from config import AgentSettings

from .actions import (Action, AgentBrowserException, Click, Inspect, Reset,
                      Search)
from .document import BrowserDocument
from .js import read
from .view import BrowserView

logger = logging.getLogger(__name__)


class AgentBrowser:
    def __init__(self, page: Page, settings: AgentSettings):
        self.page = page
        self.document = BrowserDocument(
            page, settings.action_interval_seconds, settings.max_retry_after_seconds,
        )
        self.view = BrowserView(self.document)

    def _link_destination(self, locator: Locator) -> str | None:
        try:
            href = read(self.page, locator.evaluate, "link_destination", timeout=1000)
        except Error:
            return None
        if not href:
            return None
        url = urlsplit(href)
        if (
            url.scheme not in {"http", "https"}
            or urldefrag(href).url == urldefrag(self.page.url).url
            or self.document.is_unavailable(href)
        ):
            return None
        return href

    def act(self, action: Action, follow_unchanged_link: bool = False) -> str:
        match action:
            case Reset():
                self.view.reset()
                return "Returned to the full page"

            case Inspect(reference):
                self.view.inspect(self.view.resolve_reference(reference))
                return "Inspected element"

            case Search(reference, query):
                if not query:
                    raise ValueError("Missing search query")

                locator = self.view.resolve_reference(reference)
                self.document.throttle()
                try:
                    locator.fill(query, timeout=3000)
                    locator.press("Enter", timeout=3000)
                except Error as exc:
                    raise AgentBrowserException("The search field could not be used.") from exc

                self.view.reset()
                return f"Submitted search for {query!r}"

            case Click(reference):
                return self.click(self.view.resolve_reference(reference), follow_unchanged_link)

    def click(self, locator: Locator, follow_unchanged_link: bool = False) -> str:
        self.document.throttle()
        destination = self._link_destination(locator) if follow_unchanged_link else None
        if destination is not None:
            logger.info("Click target: %s", destination)
            before = self.document.dom_state()
        try:
            locator.click(timeout=3000)
        except Error as exc:
            raise AgentBrowserException(
                "The element could not be clicked. Try another element."
            ) from exc

        self.view.reset()
        if destination is not None:
            try:
                self.document.wait_for_dom_change(before, timeout=3000)
            except TimeoutError:
                if self.document.dom_state() == before:
                    self.document.throttle()
                    logger.info("Link click had no effect; navigating to %s", destination)
                    try:
                        self.page.goto(destination, wait_until="domcontentloaded")
                    except Error as exc:
                        raise AgentBrowserException(
                            "Direct navigation to the link failed."
                        ) from exc
                    return f"Followed link directly to {destination}"

        return "Clicked element. Verify the result."

    @classmethod
    @contextmanager
    def open(cls, settings: AgentSettings) -> Generator["AgentBrowser", None, None]:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                session = cls(page, settings)
                page.goto(settings.start_url, wait_until="domcontentloaded")
                yield session
            finally:
                browser.close()
