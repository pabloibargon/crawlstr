"""Main-frame navigation, HTTP availability and DOM settling."""
import logging
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic
from typing import NamedTuple
from urllib.parse import urlsplit

from playwright.sync_api import Error, Page, Response, TimeoutError

from .js import load, read

logger = logging.getLogger(__name__)


class DOMState(NamedTuple):
    url: str
    html: str


class BrowserDocument:
    def __init__(
        self,
        page: Page,
        action_interval_seconds: float,
        max_retry_after_seconds: float,
    ):
        self.page = page
        self.action_interval_seconds = action_interval_seconds
        self.max_retry_after_seconds = max_retry_after_seconds
        self._retried_rate_limited_urls: set[str] = set()
        self._last_interaction = monotonic()
        self.response: Response | None = None
        self._failed_urls: set[str] = set()
        self._rate_limited_hosts: set[str] = set()
        page.on("response", self._on_response)

    @property
    def origin(self) -> tuple[str, str]:
        return urlsplit(self.page.url)[:2]

    def is_unavailable(self, url: str) -> bool:
        return url in self._failed_urls or urlsplit(url).hostname in self._rate_limited_hosts

    @property
    def has_unavailable_destinations(self) -> bool:
        return bool(self._failed_urls or self._rate_limited_hosts)

    @property
    def failed_response(self) -> Response | None:
        response = self.response
        return response if response is not None and response.status >= 400 else None

    def check_availability(self, retry: bool = True) -> bool:
        if retry and self._retry_rate_limited_document():
            self.stabilize()

        response = self.failed_response
        if response is None:
            return True

        logger.warning("Document unavailable: HTTP %s at %s", response.status, response.url)
        self._failed_urls.add(response.url)
        if response.status == 429:
            host = urlsplit(response.url).hostname
            if host is not None and host not in self._rate_limited_hosts:
                self._rate_limited_hosts.add(host)
                logger.warning("Rate-limited host excluded for this run: %s", host)
        return False

    def dom_state(self) -> DOMState:
        url, html = read(self.page, self.page.evaluate, "dom_state")
        return DOMState(url, html)

    def wait_for_dom_change(self, dom: DOMState, *, timeout: float) -> None:
        self.page.wait_for_function(
            load("dom_changed"), arg=dom, polling=200, timeout=timeout
        )

    def stabilize(self, dom: DOMState | None = None) -> DOMState:
        if dom is None:
            dom = self.dom_state()
        deadline = monotonic() + 5
        while (remaining := deadline - monotonic()) > 0:
            try:
                self.wait_for_dom_change(dom, timeout=min(1000, remaining * 1000))
            except TimeoutError:
                return dom
            dom = self.dom_state()
        return dom

    def _on_response(self, response: Response) -> None:
        request = response.request
        if (
            request.resource_type == "document"
            and request.is_navigation_request()
            and request.frame == self.page.main_frame
        ):
            self.response = response

    def throttle(self) -> None:
        remaining = self.action_interval_seconds - (monotonic() - self._last_interaction)
        if remaining > 0:
            self.page.wait_for_timeout(remaining * 1000)
        self._last_interaction = monotonic()

    def _retry_rate_limited_document(self) -> bool:
        response = self.response
        if (
            response is None
            or response.status != 429
            or response.request.method != "GET"
            or response.url in self._retried_rate_limited_urls
        ):
            return False

        retry_after = response.header_value("retry-after")
        if retry_after is None:
            return False

        try:
            retry_after = retry_after.strip()
            if retry_after.isascii() and retry_after.isdecimal():
                delay = int(retry_after)
            else:
                retry_at = parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                delay = max(0.0, (retry_at - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return False

        if delay > self.max_retry_after_seconds:
            logger.warning("Retry-After %.1fs exceeds the configured wait limit", delay)
            return False

        self._retried_rate_limited_urls.add(response.url)
        logger.warning("HTTP 429 at %s; Retry-After: waiting %.1fs", response.url, delay)
        if delay > 0:
            self.page.wait_for_timeout(delay * 1000)
        self.throttle()

        try:
            retried = self.page.reload(wait_until="domcontentloaded")
        except Error as exc:
            logger.warning("Could not retry the rate-limited page: %s", exc)
            return False

        if retried is None:
            return False

        self.response = retried
        return True

    def go_back(self, previous_url: str | None) -> bool:
        page = self.page
        if (
            previous_url is None
            or previous_url == page.url
            or self.is_unavailable(previous_url)
        ):
            logger.warning("No safe previous page to return to; stopping navigation")
            return False

        self.throttle()
        self.response = None
        try:
            back_response = page.go_back(wait_until="domcontentloaded")
        except Error as exc:
            logger.warning("Could not return to previous page: %s", exc)
            return False

        if back_response is not None:
            self.response = back_response
        if page.url != previous_url or self.failed_response is not None:
            logger.warning("Could not return to the expected available page; stopping navigation")
            return False

        logger.info("Returned to %s", page.url)
        return True
