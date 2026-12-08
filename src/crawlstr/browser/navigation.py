"""Guard Chromium requests and redirects before they reach the network."""

from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Page, Response

from .actions.action import ActionException
from .robots import Robots


class PageNavigation:
    def __init__(self, page: Page, robots: Robots | None):
        self._page = page
        self._robots = robots
        self._origin: tuple[str, str] | None = None
        self.block_reason: str | None = None
        self._cdp = page.context.new_cdp_session(page)
        self._main_frame_id = self._cdp.send("Page.getFrameTree")["frameTree"]["frame"][
            "id"
        ]
        self._cdp.on("Fetch.requestPaused", self._route_request)
        self._cdp.send(
            "Fetch.enable",
            {} if robots is not None else {"patterns": [{"resourceType": "Document"}]},
        )

    def goto(self, url: str) -> Response | None:
        self.block_reason = None
        try:
            return self._page.goto(url, wait_until="domcontentloaded")
        finally:
            self.require_allowed()

    def lock_to_current_origin(self) -> None:
        self._origin = urlsplit(self._page.url)[:2]

    def allows(self, url: str) -> bool:
        return self._origin is None or urlsplit(url)[:2] == self._origin

    def require_allowed(self) -> None:
        if self.block_reason is not None:
            raise ActionException(self.block_reason)

    def _route_request(self, event: dict[str, Any]) -> None:
        request = {"requestId": event["requestId"]}
        url = event["request"]["url"]
        navigation = (
            event["resourceType"] == "Document"
            and event["frameId"] == self._main_frame_id
        )
        reason = None
        if navigation and not self.allows(url):
            reason = "Navigation outside the starting site was blocked."
        elif self._robots is not None:
            reason = self._robots.denial_reason(url)

        if reason is None:
            self._cdp.send("Fetch.continueRequest", request)
        elif navigation:
            self.block_reason = reason
            # A 204 cancels the navigation while keeping the current document.
            self._cdp.send("Fetch.fulfillRequest", {**request, "responseCode": 204})
        else:
            self._cdp.send(
                "Fetch.failRequest", {**request, "errorReason": "BlockedByClient"}
            )
