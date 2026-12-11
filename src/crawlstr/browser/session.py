"""Playwright session lifetime"""

import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager
from time import monotonic
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Error, Page, TimeoutError, sync_playwright

from ..config import Config
from .actions import Action
from .actions.action import ActionException
from .aria import AriaSnapshot
from .js import load, read
from .navigation import PageNavigation
from .render import RenderedView, Renderer
from .robots import USER_AGENT, Robots

logger = logging.getLogger(__name__)


class AgentBrowser:
    def __init__(
        self,
        page: Page,
        config: Config,
        capture_snapshots: bool = True,
        *,
        start_url: str | None = None,
    ):
        self.page = page
        self.config = config
        self.capture_snapshots = capture_snapshots
        self._last_interaction = 0.0
        self._robots = Robots(config.browser.global_timeout / 1000)
        self._navigation = PageNavigation(
            page, self._robots if start_url is not None else None
        )
        if start_url is not None:
            self._navigation.goto(start_url)
        self._navigation.lock_to_current_origin()
        self.stabilize()
        self.renderer = Renderer()
        self.aria_snapshot = (
            AriaSnapshot.from_locator(self.page.locator("body"))
            if self.capture_snapshots
            else AriaSnapshot([], {})
        )

    def allows_navigation(self, url: str) -> bool:
        return self._navigation.allows(url)

    @property
    def navigation_blocked(self) -> bool:
        return self._navigation.block_reason is not None

    def fetch_html(self, url: str) -> tuple[str, str] | None:
        """Return the final URL and HTML from a separate page in this context."""
        page = self.page.context.new_page()
        try:
            response = PageNavigation(page, self._robots).goto(url)
            if response is None or not response.ok:
                return None
            media_type = response.headers.get("content-type", "").partition(";")[0]
            if media_type.strip().lower() not in {
                "",
                "text/html",
                "application/xhtml+xml",
            }:
                return None
            self.stabilize(page)
            return page.url, page.content()
        except (Error, ActionException) as exc:
            logger.warning("Could not load detail page %s: %s", url, exc)
            return None
        finally:
            page.close()

    def fetch_document(self, url: str) -> bytes | None:
        """Download a document with the browser's cookies and robots policy."""
        request = self.page.context.request
        try:
            for _ in range(6):
                if urlsplit(url).scheme not in {"http", "https"}:
                    return None
                if reason := self._robots.denial_reason(url):
                    logger.warning("Skipping document %s: %s", url, reason)
                    return None
                response = request.get(
                    url, max_redirects=0, headers={"User-Agent": USER_AGENT}
                )
                try:
                    if response.ok:
                        return response.body()
                    location = response.headers.get("location")
                    if response.status not in {301, 302, 303, 307, 308} or not location:
                        logger.warning(
                            "Could not load document %s: HTTP %s", url, response.status
                        )
                        return None
                    url = urljoin(response.url, location)
                finally:
                    response.dispose()
        except (Error, ValueError) as exc:
            logger.warning("Could not load document %s: %s", url, exc)
        else:
            logger.warning("Too many redirects for document %s", url)
        return None

    def stabilize(self, page: Page | None = None) -> None:
        page = page if page is not None else self.page
        deadline = monotonic() + self.config.browser.global_timeout / 1000
        state = read(page, page.evaluate, "dom_state")
        stable_since = monotonic()
        while monotonic() < deadline:
            page.wait_for_timeout(200)
            current = read(page, page.evaluate, "dom_state")
            if current != state:
                state, stable_since = current, monotonic()
            elif monotonic() - stable_since >= 1:
                page.wait_for_timeout(3000)
                return
        raise TimeoutError("Page did not stabilize within the configured timeout")

    def act(self, action: Action) -> None:
        if action.changes_page:
            self._interact(action.act)
        else:
            action.act()

    def go_back(self) -> None:
        self._interact(lambda: self.page.go_back(wait_until="domcontentloaded"))

    def go_to(self, url: str) -> None:
        self._interact(lambda: self._navigation.goto(url))

    def _interact(self, operation: Callable[[], object]) -> None:
        remaining = self.config.browser.action_interval_seconds - (
            monotonic() - self._last_interaction
        )
        if remaining > 0:
            self.page.wait_for_timeout(remaining * 1000)
        self._last_interaction = monotonic()
        self._navigation.block_reason = None
        try:
            operation()
            if not self.navigation_blocked:
                self.stabilize()
                if self.capture_snapshots:
                    self.aria_snapshot = AriaSnapshot.from_locator(
                        self.page.locator("body")
                    )
        except Error as exc:
            raise ActionException(str(exc)) from exc
        finally:
            self._navigation.require_allowed()

    @classmethod
    @contextmanager
    def open(
        cls, config: Config, capture_snapshots: bool = True
    ) -> Generator["AgentBrowser", None, None]:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(
                service_workers="block", user_agent=USER_AGENT
            )
            context.add_init_script(script=load("init_script"))
            context.set_default_timeout(config.browser.global_timeout)
            try:
                page = context.new_page()
                session = cls(
                    page,
                    config,
                    capture_snapshots=capture_snapshots,
                    start_url=config.agent.start_url,
                )
                yield session
            finally:
                context.close()
                browser.close()

    def render(self) -> RenderedView:
        return self.renderer.render(self.aria_snapshot)

    def set_available_actions(self, actions: frozenset[type[Action]]) -> None:
        self.renderer.actions = actions
