"""Scoped browser observations, reference resolution and candidate generation."""
import logging

from playwright.sync_api import Error, Frame, Locator, Response, TimeoutError

from .actions import Action, AgentBrowserException, Candidate, Click, Reset
from .aria import RenderedView, hidden_block_snapshots, render_view
from .document import BrowserDocument
from .js import read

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
        self.page.on("framenavigated", self._on_frame_navigated)

    def _on_frame_navigated(self, frame: Frame) -> None:
        if frame == self.page.main_frame:
            self.reset()

    def remember_information_groups(self, groups: list[list[Locator]]) -> None:
        self._information_document = (self.page.url, self.document.response)
        self._information_groups = groups
        self._hidden_blocks = None

    @property
    def text(self) -> str:
        return self._rendered.text

    def _render(self) -> None:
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

    def resolve_reference(self, reference: int) -> Locator:
        try:
            return self._rendered.references[reference]
        except KeyError as exc:
            raise AgentBrowserException(f"Element reference {reference} is unavailable.") from exc

    def observe(
        self, *, excluded_urls: set[str] | None = None
    ) -> dict[str, Candidate[Action]]:
        """Refresh the scoped view and return actions for its current references."""
        self._render()
        logger.debug("ARIA view:\n%s", self.text)
        candidates = self._rendered.actions.copy()
        if excluded_urls or self.document.has_unavailable_destinations:
            candidates = {
                key: candidate for key, candidate in candidates.items()
                if not isinstance(candidate.action, Click)
                or not self._excluded_link(candidate.action.reference, excluded_urls)
            }

        if not self.is_root:
            candidates["reset"] = Candidate(
                action=Reset(),
                description="Return to the full page view.",
            )

        return candidates

    def _excluded_link(self, reference: int, excluded_urls: set[str] | None) -> bool:
        locator = self._rendered.references[reference]
        try:
            href = read(self.page, locator.evaluate, "closest_link", timeout=1000)
        except Error:
            return True
        return bool(href) and (
            (excluded_urls is not None and href in excluded_urls)
            or self.document.is_unavailable(href)
        )
