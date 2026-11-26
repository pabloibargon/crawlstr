"""Document lifecycle, HTTP failures and interaction timing for one page."""
import logging
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import Error, Page, Response, TimeoutError

from .js import load

logger = logging.getLogger(__name__)


class BrowserDocument:
    def __init__(
        self,
        page: Page,
        response: Response | None = None,
        *,
        action_interval_seconds: float = 3.0,
        max_retry_after_seconds: float = 60.0,
    ):
        self.page = page
        self.action_interval_seconds = action_interval_seconds
        self.max_retry_after_seconds = max_retry_after_seconds
        self._retried_rate_limited_urls: set[str] = set()
        self._last_interaction = monotonic()
        self.response = response
        self.failed_urls: set[str] = set()
        self.rate_limited_hosts: set[str] = set()
        page.on("response", self._on_response)

    @property
    def origin(self) -> tuple[str, str]:
        return urlsplit(self.page.url)[:2]

    def is_unavailable(self, url: str) -> bool:
        return url in self.failed_urls or urlsplit(url).hostname in self.rate_limited_hosts

    def remember_failed_response(self, response: Response) -> None:
        self.failed_urls.add(response.url)
        if response.status == 429:
            host = urlsplit(response.url).hostname
            if host is not None:
                self.rate_limited_hosts.add(host)
                logger.warning("Rate-limited host excluded for this run: %s", host)

    def dom_state(self) -> list[str]:
        for attempt in range(3):
            try:
                return self.page.evaluate(load("dom_state"))
            except Error as exc:
                if "Execution context was destroyed" not in str(exc) or attempt == 2:
                    raise
                logger.warning("Document changed while reading DOM state; retrying")
                self.page.wait_for_timeout(250)
                self.page.wait_for_load_state("domcontentloaded", timeout=5000)

    def wait_for_dom_change(self, dom: list[str], *, timeout: float) -> None:
        self.page.wait_for_function(
            load("dom_changed"), arg=dom, polling=200, timeout=timeout
        )

    def wait_for_stable_dom(self, dom: list[str]) -> list[str]:
        deadline = monotonic() + 5
        while (remaining := deadline - monotonic()) > 0:
            try:
                self.wait_for_dom_change(dom, timeout=min(1000, remaining * 1000))
            except TimeoutError:
                return dom
            dom = self.dom_state()
        return dom

    def stabilize(self) -> list[str]:
        return self.wait_for_stable_dom(self.dom_state())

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

    def retry_rate_limited_document(self) -> bool:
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
        if (
            page.url != previous_url
            or (
                self.response is not None
                and self.response.status >= 400
            )
        ):
            logger.warning("Could not return to the expected available page; stopping navigation")
            return False

        logger.info("Returned to %s", page.url)
        return True
