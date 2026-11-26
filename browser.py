from collections.abc import Generator
from contextlib import contextmanager
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

from playwright.sync_api import Error, Locator, Page, Response, TimeoutError, sync_playwright
from pydantic import BaseModel

from aria_tree import view

ActionVerb = Literal["click", "inspect", "reset", "search"]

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
    ):
        self.page = page
        self.action_interval_seconds = action_interval_seconds
        self._last_interaction = monotonic()
        self.document_response = response
        self.failed_urls: set[str] = set()
        self.rate_limited_hosts: set[str] = set()
        page.on("response", self._on_response)
        self._references: dict[int, Locator] = {}
        self._current_loc = self.page.locator("body")
        self.is_root = True
        self.update_view()

    def _on_response(self, response: Response) -> None:
        request = response.request
        if (
            request.resource_type == "document"
            and request.is_navigation_request()
            and request.frame == self.page.main_frame
        ):
            self.document_response = response

    def update_view(self):
        self.view, self._references, self._available_actions = view(
            self._current_loc, expanded=not self.is_root
        )

    def reset(self):
        self._current_loc = self.page.locator("body")
        self.is_root = True

    def throttle(self) -> None:
        remaining = self.action_interval_seconds - (monotonic() - self._last_interaction)
        if remaining > 0:
            self.page.wait_for_timeout(remaining * 1000)
        self._last_interaction = monotonic()

    def act(self, action: Action) -> str:
        if action.verb == "reset":
            self.reset()
            return "Returned to the full page"

        if action.reference is None:
            raise ValueError("Missing element reference")

        locator = self._references[action.reference]

        match action.verb:
            case "inspect":
                self._current_loc = locator
                self.is_root = False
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
                self.throttle()
                try:
                    locator.click(timeout=3000)
                except TimeoutError as exc:
                    raise ElementNotClickable() from exc

                self.reset()
                return "Clicked element. Verify the result."

        raise ValueError(f"Unsupported action: {action.verb}")

    def candidates(self) -> dict[str, Candidate]:
        candidates = {}

        for (verb, ref), description in self._available_actions.items():
            if verb == "click" and (self.failed_urls or self.rate_limited_hosts):
                try:
                    href = self._references[ref].evaluate(
                        """element => {
                            const link = element.closest('a[href]');
                            return link ? new URL(link.getAttribute('href'), document.baseURI).href : null;
                        }""",
                        timeout=1000,
                    )
                except Error:
                    continue
                if href and (
                    href in self.failed_urls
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
        cls, url: str, *, action_interval_seconds: float = 3.0
    ) -> Generator["AgentBrowser", None, None]:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                response = page.goto(url, wait_until="domcontentloaded")
                yield cls(page, response, action_interval_seconds=action_interval_seconds)
            finally:
                browser.close()
