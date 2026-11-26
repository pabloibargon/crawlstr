"""Scoped browser observations, reference resolution and candidate generation."""
import logging

from playwright.sync_api import Error, Locator, Response, TimeoutError

from .actions import Action, Candidate
from .aria import RenderedView, hidden_block_snapshots, render_view
from .document import BrowserDocument
from .js import load

logger = logging.getLogger(__name__)


class BrowserView:
    def __init__(self, document: BrowserDocument):
        self.document = document
        self.page = document.page
        self._rendered = RenderedView("", {}, {})
        self._current_loc = self.page.locator("body")
        self.is_root = True
        self._information_document: tuple[str, Response | None] | None = None
        self._information_groups: list[list[Locator]] = []
        self._hidden_blocks: dict[str, list[list]] | None = None

    def remember_information_groups(self, groups: list[list[Locator]]) -> None:
        self._information_document = (self.page.url, self.document.response)
        self._information_groups = groups
        self._hidden_blocks = None

    @property
    def text(self) -> str:
        return self._rendered.text

    def update(self) -> None:
        if self._information_document != (self.page.url, self.document.response):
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
                self._rendered = render_view(
                    self._current_loc, expanded=not self.is_root,
                    hidden_blocks=self._hidden_blocks,
                )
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

    def reset(self) -> None:
        self._current_loc = self.page.locator("body")
        self.is_root = True

    def inspect(self, locator: Locator) -> None:
        self._current_loc = locator
        self.is_root = False

    def action_locator(self, action: Action) -> Locator:
        if action.reference is None:
            raise ValueError("Missing element reference")
        return self._rendered.references[action.reference]

    def candidates(
        self, *, excluded_urls: set[str] | None = None
    ) -> dict[str, Candidate]:
        candidates = {}
        unavailable_urls = self.document.failed_urls | (excluded_urls or set())

        for (verb, ref), description in self._rendered.actions.items():
            if verb == "click" and (unavailable_urls or self.document.rate_limited_hosts):
                try:
                    href = self._rendered.references[ref].evaluate(
                        load("closest_link"), timeout=1000,
                    )
                except Error:
                    continue
                if href and (
                    href in unavailable_urls or self.document.is_unavailable(href)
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
