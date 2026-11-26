import logging
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic
from typing import Any, Literal
from urllib.parse import urldefrag, urlsplit

from playwright.sync_api import Error, Locator, Page, Response, TimeoutError, sync_playwright
from pydantic import BaseModel

from .aria import hidden_block_snapshots, render_view
from .js import load

logger = logging.getLogger(__name__)

ActionVerb = Literal["click", "inspect", "reset", "search", "back"]


class AgentBrowserException(Exception):
    pass


class ElementNotClickable(AgentBrowserException):
    def __init__(self):
        super().__init__("The element could not be clicked. Try another element.")


class Action(BaseModel):
    verb: ActionVerb
    reference: int | None = None
    query: str | None = None


class FinishStatus(BaseModel):
    verb: Literal["finish"] = "finish"
    status: Literal["success", "not found", "failed"]


class Candidate(BaseModel):
    action: Action | FinishStatus
    description: str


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
        self.action_interval_seconds = action_interval_seconds
        self.max_retry_after_seconds = max_retry_after_seconds
        self._retried_rate_limited_urls: set[str] = set()
        self._last_interaction = monotonic()
        self.document_response = response
        self.failed_urls: set[str] = set()
        self.rate_limited_hosts: set[str] = set()
        page.on("response", self._on_response)
        self.view = ""
        self._references: dict[int, Locator] = {}
        self._available_actions: dict[tuple[str, int], str] = {}
        self._current_loc = self.page.locator("body")
        self.is_root = True
        self._information_document: tuple[str, Response | None] | None = None
        self._information_groups: list[list[Locator]] = []
        self._hidden_blocks: dict[str, list[list]] | None = None

    def remember_information_groups(self, groups: list[list[Locator]]) -> None:
        self._information_document = (self.page.url, self.document_response)
        self._information_groups = groups
        self._hidden_blocks = None

    def evaluate(
        self,
        script: str,
        arg: Any = None,
        *,
        locator: Locator | None = None,
        timeout: float | None = None,
    ) -> Any:
        source = load(script)
        if locator is not None:
            return locator.evaluate(source, arg, timeout=timeout)

        for attempt in range(3):
            try:
                return self.page.evaluate(source, arg)
            except Error as exc:
                if (
                    script != "dom_state"
                    or "Execution context was destroyed" not in str(exc)
                    or attempt == 2
                ):
                    raise
                logger.warning("Document changed while reading DOM state; retrying")
                self.page.wait_for_timeout(250)
                self.page.wait_for_load_state("domcontentloaded", timeout=5000)

    def evaluate_all(self, script: str, arg: Any = None, *, locator: Locator) -> Any:
        return locator.evaluate_all(load(script), arg)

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
            dom = self.evaluate("dom_state")
        return dom

    def _on_response(self, response: Response) -> None:
        request = response.request
        if (
            request.resource_type == "document"
            and request.is_navigation_request()
            and request.frame == self.page.main_frame
        ):
            self.document_response = response

    def update_view(self):
        if self._information_document != (self.page.url, self.document_response):
            self.remember_information_groups([])

        if self._hidden_blocks is None:
            try:
                self._hidden_blocks = hidden_block_snapshots(
                    self.page.locator("body"), self._information_groups
                )
            except Error as exc:
                logger.warning("Could not prepare repeated block compression: %s", exc)
                self._hidden_blocks = {}
            logger.debug("ARIA compression prepared for %d repeated blocks",
                         sum(map(len, self._hidden_blocks.values())))

        for attempt in range(3):
            try:
                rendered = render_view(
                    self._current_loc, expanded=not self.is_root,
                    hidden_blocks=self._hidden_blocks,
                )
                self.view = rendered.text
                self._references = rendered.references
                self._available_actions = rendered.actions
                return
            except Error as exc:
                if not (
                    isinstance(exc, TimeoutError)
                    or str(exc).startswith("Locator.normalize: No element matching")
                ):
                    raise
                if attempt == 2:
                    raise
                logger.warning("ARIA view could not be resolved; rebuilding from the full page")
                self.reset()
                self.page.wait_for_timeout(250)

    def reset(self):
        self._current_loc = self.page.locator("body")
        self.is_root = True

    def inspect(self, locator: Locator) -> None:
        self._current_loc = locator
        self.is_root = False

    def action_locator(self, action: Action) -> Locator:
        if action.reference is None:
            raise ValueError("Missing element reference")
        return self._references[action.reference]

    def throttle(self) -> None:
        remaining = self.action_interval_seconds - (monotonic() - self._last_interaction)
        if remaining > 0:
            self.page.wait_for_timeout(remaining * 1000)
        self._last_interaction = monotonic()

    def retry_rate_limited_document(self) -> bool:
        response = self.document_response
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

        self.document_response = retried
        self.reset()
        return True

    def go_back(self, previous_url: str | None) -> bool:
        page = self.page
        if (
            previous_url is None
            or previous_url == page.url
            or previous_url in self.failed_urls
            or urlsplit(previous_url).hostname in self.rate_limited_hosts
        ):
            logger.warning("No safe previous page to return to; stopping navigation")
            return False

        self.throttle()
        self.document_response = None
        try:
            back_response = page.go_back(wait_until="domcontentloaded")
        except Error as exc:
            logger.warning("Could not return to previous page: %s", exc)
            return False

        if back_response is not None:
            self.document_response = back_response
        if (
            page.url != previous_url
            or (
                self.document_response is not None
                and self.document_response.status >= 400
            )
        ):
            logger.warning("Could not return to the expected available page; stopping navigation")
            return False

        logger.info("Returned to %s", page.url)
        self.reset()
        return True

    def _link_destination(self, locator: Locator) -> str | None:
        try:
            href = self.evaluate(
                "link_destination",
                locator=locator,
                timeout=1000,
            )
        except Error:
            return None
        if not href:
            return None
        url = urlsplit(href)
        if (
            url.scheme not in {"http", "https"}
            or urldefrag(href).url == urldefrag(self.page.url).url
            or href in self.failed_urls
            or url.hostname in self.rate_limited_hosts
        ):
            return None
        return href

    def act(self, action: Action, *, follow_unchanged_link: bool = False) -> str:
        if action.verb == "reset":
            self.reset()
            return "Returned to the full page"

        locator = self.action_locator(action)

        match action.verb:
            case "inspect":
                self.inspect(locator)
                return "Inspected element"

            case "search":
                if not action.query:
                    raise ValueError("Missing search query")

                self.throttle()
                try:
                    locator.fill(action.query, timeout=3000)
                    locator.press("Enter", timeout=3000)
                except Error as exc:
                    raise AgentBrowserException("The search field could not be used.") from exc

                self.reset()
                return f"Submitted search for {action.query!r}"

            case "click":
                return self.click(locator, follow_unchanged_link=follow_unchanged_link)

        raise ValueError(f"Unsupported action: {action.verb}")

    def click(self, locator: Locator, *, follow_unchanged_link: bool = False) -> str:
        self.throttle()
        destination = (
            self._link_destination(locator)
            if follow_unchanged_link
            else None
        )
        if destination is not None:
            logger.info("Click target: %s", destination)
            before = self.evaluate("dom_state")
            response = self.document_response
            open_pages = set(self.page.context.pages)
        try:
            locator.click(timeout=3000)
        except Error as exc:
            raise ElementNotClickable() from exc

        self.reset()
        if destination is not None:
            try:
                self.wait_for_dom_change(before, timeout=3000)
            except TimeoutError:
                if (
                    self.document_response is response
                    and set(self.page.context.pages) == open_pages
                    and self.evaluate("dom_state") == before
                ):
                    self.throttle()
                    logger.info("Link click had no effect; navigating to %s", destination)
                    try:
                        self.page.goto(destination, wait_until="domcontentloaded")
                    except Error as exc:
                        raise AgentBrowserException(
                            "Direct navigation to the link failed."
                        ) from exc
                    return f"Followed link directly to {destination}"

        return "Clicked element. Verify the result."


    def candidates(
        self, *, excluded_urls: set[str] | None = None
    ) -> dict[str, Candidate]:
        candidates = {}
        unavailable_urls = self.failed_urls | (excluded_urls or set())

        for (verb, ref), description in self._available_actions.items():
            if verb == "click" and (unavailable_urls or self.rate_limited_hosts):
                try:
                    href = self.evaluate(
                        "closest_link",
                        locator=self._references[ref],
                        timeout=1000,
                    )
                except Error:
                    continue
                if href and (
                    href in unavailable_urls
                    or urlsplit(href).hostname in self.rate_limited_hosts
                ):
                    continue

            candidates[f"{verb}_{ref}"] = Candidate(
                action=Action(verb=verb, reference=ref),
                description=description,
            )

        if not self.is_root:
            candidates["reset"] = Candidate(
                action=Action(verb="reset"),
                description="Return to the full page view.",
            )

        return candidates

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
