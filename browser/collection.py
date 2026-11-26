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
        if structure is not None:
            parent_selector = structure["parent"]
            parent = (body.locator(parent_selector) if parent_selector else body).normalize()
            if parent.count() == 1:
                for selector in structure["selectors"]:
                    items = parent.locator(selector).filter(visible=True)
                    if browser.evaluate_all("matches_information_group", members, locator=items):
                        logger.info("Compiled collection of %d items: %s", len(members), items)
                        return CompiledCollection(parent=parent, items=items)
    except Error as exc:
        logger.warning("Could not compile information collection: %s", exc)

    logger.warning("No reusable locator matched the exact discovered collection")
    return None
