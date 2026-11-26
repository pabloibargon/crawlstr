import logging
from dataclasses import dataclass
from time import monotonic

from playwright.sync_api import Error, Locator

from .document import BrowserDocument
from .js import read

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RecordPage:
    """An ordered extraction paired with the identities used for deduplication."""

    blocks: list[str]
    identities: list[str]


@dataclass(frozen=True)
class CompiledCollection:
    parent: Locator
    items: Locator

    def identities(self) -> list[str]:
        if self.parent.count() != 1:
            return []
        identities = read(self.items.page, self.items.evaluate_all, "collection_identities")
        return identities if all(identities) else []

    def read_page(self, identities: list[str]) -> RecordPage | None:
        if self.parent.count() != 1:
            logger.warning("Compiled collection parent is missing or ambiguous")
            return None

        blocks = [item.aria_snapshot(timeout=3000) for item in self.items.all()]
        if not all(block.strip() for block in blocks):
            return None
        if len(blocks) != len(identities) or self.identities() != identities:
            return None
        return RecordPage(blocks=blocks, identities=identities)

    def read_changed_page(
        self, document: BrowserDocument, previous_ids: list[str], seen: set[str],
    ) -> RecordPage | None:
        deadline = monotonic() + 10.0
        previous = set(previous_ids)
        origin = document.origin
        response = document.response
        stable_ids: list[str] = []
        stable_since = 0.0
        current_ids: list[str] = []

        while monotonic() < deadline:
            if (
                document.origin != origin
                or document.response is not response
            ):
                logger.warning("Document changed while waiting for the compiled collection")
                return None

            current_ids = self.identities()
            now = monotonic()
            if current_ids and set(current_ids) != previous and not seen.issuperset(current_ids):
                if current_ids != stable_ids:
                    stable_ids = current_ids
                    stable_since = now
                elif now - stable_since >= 1.0:
                    page = self.read_page(current_ids)
                    if page is None or document.response is not response or document.origin != origin:
                        logger.warning("Compiled collection changed while being read")
                        return None
                    return page
            else:
                stable_ids = []

            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            document.page.wait_for_timeout(min(200, remaining * 1000))

        logger.info(
            "Timed out waiting for a stable collection change; matched %d records, %d unseen",
            len(current_ids), len(set(current_ids) - seen),
        )
        return None


def compile_collection(
    body: Locator, members: list[str]
) -> CompiledCollection | None:
    try:
        page = body.page
        structure = read(page, body.evaluate, "collection_selectors", members)
        if "error" in structure:
            logger.warning("Cannot compile collection: %s", structure["error"])
            return None

        parent_selector = structure["parent"]
        original_parent = body.locator(parent_selector) if parent_selector else body
        logger.info(
            "Compiling %d discovered items; original parent: %s | matched %d elements",
            len(members), parent_selector or "body", original_parent.count(),
        )
        parent = original_parent.normalize()
        parent_match = read(
            page, parent.evaluate_all, "matches_information_group", [parent_selector],
        )
        logger.info(
            "Normalized collection parent: %s | matched %d | original parent matched: %s",
            parent, parent_match["matched"], parent_match["matches"],
        )
        if parent_match["matched"] == 1:
            for selector in structure["selectors"]:
                candidate = parent.locator(selector)
                logger.info(
                    "Trying collection selector: %s | unfiltered native matches: %d | "
                    "unfiltered Playwright matches: %d",
                    selector, structure["nativeCounts"][selector], candidate.count(),
                )
                items = candidate.filter(visible=True)
                match = read(page, items.evaluate_all, "matches_information_group", members)
                logger.info(
                    "Collection selector: expected %d | matched %d | missing %d | "
                    "unexpected %d | exact ordered match: %s",
                    len(members), match["matched"], match["missing"],
                    match["unexpected"], match["matches"],
                )
                if match["unexpectedExamples"]:
                    logger.info("Unexpected elements (up to 3): %s", match["unexpectedExamples"])
                if match["matches"]:
                    logger.info("Compiled collection of %d items: %s", len(members), items)
                    return CompiledCollection(parent=parent, items=items)
    except Error as exc:
        logger.warning("Could not compile information collection: %s", exc)

    logger.warning("No reusable locator matched the exact discovered collection")
    return None


@dataclass(frozen=True)
class CollectionExtraction:
    page: RecordPage
    collection: CompiledCollection | None


def extract_collection(body: Locator, members: list[str]) -> CollectionExtraction:
    """Compile validated members, falling back to their original snapshots."""
    collection = compile_collection(body, members)
    if collection is not None:
        try:
            identities = collection.identities()
            if len(identities) == len(members):
                record_page = collection.read_page(identities)
                if record_page is not None:
                    return CollectionExtraction(record_page, collection)
            logger.warning("Compiled collection changed during initial extraction")
        except Error as exc:
            logger.warning("Could not extract the compiled collection: %s", exc)

    blocks = [body.locator(selector).aria_snapshot() for selector in members]
    return CollectionExtraction(RecordPage(blocks, []), None)
