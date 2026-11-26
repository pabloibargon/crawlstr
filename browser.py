from collections.abc import Generator
from contextlib import contextmanager
from typing import Literal

from playwright.sync_api import Error, Locator, Page, TimeoutError, sync_playwright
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
    def __init__(self, page: Page):
        self.page = page
        self._references: dict[int, Locator] = {}
        self._current_loc = self.page.locator("body")
        self.is_root = True
        self.update_view()

    def update_view(self):
        self.view, self._references, self._available_actions = view(
            self._current_loc, expanded=not self.is_root
        )

    def reset(self):
        self._current_loc = self.page.locator("body")
        self.is_root = True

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

                try:
                    locator.fill(action.query, timeout=3000)
                    locator.press("Enter", timeout=3000)
                except Error as exc:
                    raise AgentBrowserException("The search field could not be used.") from exc

                self.reset()
                return f"Submitted search for {action.query!r}"

            case "click":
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
    def open(cls, url: str) -> Generator["AgentBrowser", None, None]:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(url, wait_until="domcontentloaded")
                yield cls(page)
            finally:
                browser.close()
