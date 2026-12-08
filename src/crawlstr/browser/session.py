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
        self._origin = None if start_url is not None else urlsplit(page.url)[:2]
        self._robots = (
            Robots(config.browser.global_timeout / 1000)
            if start_url is not None
            else None
        )
        self._navigation_block_reason: str | None = None
        self._cdp = page.context.new_cdp_session(page)
        self._main_frame_id = self._cdp.send("Page.getFrameTree")["frameTree"]["frame"][
            "id"
        ]
        self._cdp.on("Fetch.requestPaused", self._route_request)
        self._cdp.send(
            "Fetch.enable",
            {} if self._robots else {"patterns": [{"resourceType": "Document"}]},
        )
        if start_url is not None:
            try:
                page.goto(start_url, wait_until="domcontentloaded")
            finally:
                self._require_allowed_navigation()
            self._origin = urlsplit(page.url)[:2]
        self.stabilize()
        self.renderer = Renderer()
        self.aria_snapshot = (
            AriaSnapshot.from_locator(self.page.locator("body"))
            if self.capture_snapshots
            else AriaSnapshot([], {})
        )

    def _route_request(self, event: dict[str, Any]) -> None:
        request = {"requestId": event["requestId"]}
        url = event["request"]["url"]
        navigation = (
            event["resourceType"] == "Document"
            and event["frameId"] == self._main_frame_id
        )
        reason = None
        if navigation and not self.allows_navigation(url):
            reason = "Navigation outside the starting site was blocked."
        elif self._robots is not None:
            reason = self._robots.denial_reason(url)

        if reason is None:
            self._cdp.send("Fetch.continueRequest", request)
        elif navigation:
            self._navigation_block_reason = reason
            # A 204 cancels the navigation while keeping the current document.
            self._cdp.send("Fetch.fulfillRequest", {**request, "responseCode": 204})
        else:
            self._cdp.send(
                "Fetch.failRequest", {**request, "errorReason": "BlockedByClient"}
            )

    def allows_navigation(self, url: str) -> bool:
        return self._origin is None or urlsplit(url)[:2] == self._origin

    @property
    def navigation_blocked(self) -> bool:
        return self._navigation_block_reason is not None

    def _require_allowed_navigation(self) -> None:
        if self._navigation_block_reason is not None:
            raise ActionException(self._navigation_block_reason)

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
        self._navigation_block_reason = None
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
            self._require_allowed_navigation()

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
