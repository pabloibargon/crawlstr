"""Browser session and execution of actions against the current view."""
import logging
from collections.abc import Generator
from contextlib import contextmanager
from urllib.parse import urldefrag, urlsplit

from playwright.sync_api import Error, Locator, Page, Response, TimeoutError, sync_playwright

from .actions import Action, AgentBrowserException, ElementNotClickable
from .document import BrowserDocument
from .js import load
from .view import BrowserView

logger = logging.getLogger(__name__)


class AgentBrowser:
    def __init__(
        self,
        page: Page,
        response: Response | None = None,
        *,
        action_interval_seconds: float = 3.0,
        max_retry_after_seconds: float = 60.0,
    ):
        self.page = page
        self.document = BrowserDocument(
            page, response,
            action_interval_seconds=action_interval_seconds,
            max_retry_after_seconds=max_retry_after_seconds,
        )
        self.view = BrowserView(self.document)

    def retry_rate_limited_document(self) -> bool:
        if not self.document.retry_rate_limited_document():
            return False
        self.view.reset()
        return True

    def go_back(self, previous_url: str | None) -> bool:
        if not self.document.go_back(previous_url):
            return False
        self.view.reset()
        return True

    def _link_destination(self, locator: Locator) -> str | None:
        try:
            href = locator.evaluate(load("link_destination"), timeout=1000)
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

    def act(self, action: Action, *, follow_unchanged_link: bool = False) -> str:
        if action.verb == "reset":
            self.view.reset()
            return "Returned to the full page"

        locator = self.view.action_locator(action)

        match action.verb:
            case "inspect":
                self.view.inspect(locator)
                return "Inspected element"

            case "search":
                if not action.query:
                    raise ValueError("Missing search query")

                self.document.throttle()
                try:
                    locator.fill(action.query, timeout=3000)
                    locator.press("Enter", timeout=3000)
                except Error as exc:
                    raise AgentBrowserException("The search field could not be used.") from exc

                self.view.reset()
                return f"Submitted search for {action.query!r}"

            case "click":
                return self.click(locator, follow_unchanged_link=follow_unchanged_link)

        raise ValueError(f"Unsupported action: {action.verb}")

    def click(self, locator: Locator, *, follow_unchanged_link: bool = False) -> str:
        self.document.throttle()
        destination = (
            self._link_destination(locator)
            if follow_unchanged_link
            else None
        )
        if destination is not None:
            logger.info("Click target: %s", destination)
            before = self.document.dom_state()
            response = self.document.response
            open_pages = set(self.page.context.pages)
        try:
            locator.click(timeout=3000)
        except Error as exc:
            raise ElementNotClickable() from exc

        self.view.reset()
        if destination is not None:
            try:
                self.document.wait_for_dom_change(before, timeout=3000)
            except TimeoutError:
                if (
                    self.document.response is response
                    and set(self.page.context.pages) == open_pages
                    and self.document.dom_state() == before
                ):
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
    def open(
        cls,
        url: str,
        *,
        action_interval_seconds: float = 3.0,
        max_retry_after_seconds: float = 60.0,
    ) -> Generator["AgentBrowser", None, None]:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                response = page.goto(url, wait_until="domcontentloaded")
                yield cls(
                    page,
                    response,
                    action_interval_seconds=action_interval_seconds,
                    max_retry_after_seconds=max_retry_after_seconds,
                )
            finally:
                browser.close()
