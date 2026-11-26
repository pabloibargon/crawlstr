import logging
from dataclasses import dataclass

from playwright.sync_api import Error, Locator

from .session import AgentBrowser

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CompiledCollection:
    parent: Locator
    items: Locator

    def identities(self, browser: AgentBrowser) -> list[str]:
        if self.parent.count() != 1:
            return []
        identities = browser.evaluate_all("collection_identities", locator=self.items)
        return identities if all(identities) else []

    def read(self) -> list[str]:
        if self.parent.count() != 1:
            logger.warning("Compiled collection parent is missing or ambiguous")
            return []

        blocks = [item.aria_snapshot(timeout=3000) for item in self.items.all()]
        return blocks if all(block.strip() for block in blocks) else []


def compile_collection(
    browser: AgentBrowser, members: list[str]
) -> CompiledCollection | None:
    body = browser.page.locator("body")
    try:
        structure = browser.evaluate("collection_selectors", members, locator=body)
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
        parent_match = browser.evaluate_all(
            "matches_information_group", [parent_selector], locator=parent,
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
                match = browser.evaluate_all(
                    "matches_information_group", members, locator=items,
                )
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
