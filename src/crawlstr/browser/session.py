"""Playwright session lifetime"""

import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Error, Page, TimeoutError, sync_playwright

from ..config import Config
from .actions import Action
from .actions.action import ActionException
from .aria import AriaSnapshot
from .js import load, read
from .render import RenderedView, Renderer

logger = logging.getLogger(__name__)


class AgentBrowser:
    def __init__(self, page: Page, config: Config, capture_snapshots: bool = True):
        self.page = page
        self.config = config
        self.capture_snapshots = capture_snapshots
        self._last_interaction = 0.0
        self._origin = urlsplit(page.url)[:2]
        self.navigation_blocked = False
        self._cdp = page.context.new_cdp_session(page)
        self._main_frame_id = self._cdp.send("Page.getFrameTree")["frameTree"]["frame"][
            "id"
        ]
        self._cdp.on("Fetch.requestPaused", self._route_document)
        self._cdp.send("Fetch.enable", {"patterns": [{"resourceType": "Document"}]})
        self.stabilize()
        self.renderer = Renderer()
        self.aria_snapshot = (
            AriaSnapshot.from_locator(self.page.locator("body"))
            if self.capture_snapshots
            else AriaSnapshot([], {})
        )

    def _route_document(self, event: dict[str, Any]) -> None:
        request = {"requestId": event["requestId"]}
        if event["frameId"] == self._main_frame_id and not self.allows_navigation(
            event["request"]["url"]
        ):
            self.navigation_blocked = True
            # A 204 cancels the navigation while keeping the current document.
            self._cdp.send("Fetch.fulfillRequest", {**request, "responseCode": 204})
        else:
            self._cdp.send("Fetch.continueRequest", request)

    def allows_navigation(self, url: str) -> bool:
        return urlsplit(url)[:2] == self._origin

    def stabilize(self) -> None:
        deadline = monotonic() + self.config.browser.global_timeout / 1000
        state = read(self.page, self.page.evaluate, "dom_state")
        stable_since = monotonic()
        while monotonic() < deadline:
            self.page.wait_for_timeout(200)
            current = read(self.page, self.page.evaluate, "dom_state")
            if current != state:
                state, stable_since = current, monotonic()
            elif monotonic() - stable_since >= 1:
                self.page.wait_for_timeout(3000)
                return
        raise TimeoutError("Page did not stabilize within the configured timeout")

    def act(self, action: Action) -> None:
        if action.changes_page:
            self._interact(action.act)
        else:
            action.act()

    def go_back(self) -> None:
        self._interact(lambda: self.page.go_back(wait_until="domcontentloaded"))

    def _interact(self, operation: Callable[[], object]) -> None:
        remaining = self.config.browser.action_interval_seconds - (
            monotonic() - self._last_interaction
        )
        if remaining > 0:
            self.page.wait_for_timeout(remaining * 1000)
        self._last_interaction = monotonic()
        self.navigation_blocked = False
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
            if self.navigation_blocked:
                raise ActionException(
                    "Navigation outside the starting site was blocked."
                )

    @classmethod
    @contextmanager
    def open(
        cls, config: Config, capture_snapshots: bool = True
    ) -> Generator["AgentBrowser", None, None]:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(service_workers="block")
            context.add_init_script(script=load("init_script"))
            context.set_default_timeout(config.browser.global_timeout)
            try:
                page = context.new_page()
                page.goto(config.agent.start_url, wait_until="domcontentloaded")
                session = cls(page, config, capture_snapshots=capture_snapshots)
                yield session
            finally:
                context.close()
                browser.close()

    def render(self) -> RenderedView:
        return self.renderer.render(self.aria_snapshot)

    def set_available_actions(self, actions: frozenset[type[Action]]) -> None:
        self.renderer.actions = actions
