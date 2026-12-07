import json
import logging
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path

from playwright.sync_api import Locator

from .agents.cookies import CookieAgent
from .agents.navigation import NavigationBudgetExhausted
from .agents.pagination import PaginationAgent
from .agents.records import RecordDiscoveryAgent
from .browser import AgentBrowser
from .browser.aria import AriaItem, AriaSnapshot
from .browser.collection import compile_aria_collection
from .browser.record_groups import record_groups
from .config import Config
from .decision import DecisionClient

logger = logging.getLogger(__name__ if __name__ != "__main__" else "crawlstr.__main__")


def _emit_records(records: Iterable[list[AriaItem]], seen: set[str]) -> None:
    for items in records:
        if not items:
            continue
        record = json.dumps([asdict(item) for item in items], ensure_ascii=False)
        if record not in seen:
            print(record, flush=True)
            seen.add(record)


def _compile_records(browser: AgentBrowser, records: list[AriaItem]) -> Locator | None:
    body = browser.page.locator("body")
    snapshot = AriaSnapshot.read(body)
    if snapshot.items == browser.aria_snapshot.items:
        snapshot = browser.aria_snapshot
    group = next((group for group in record_groups(snapshot) if group == records), None)
    return compile_aria_collection(body, snapshot, group) if group else None


def _extract(browser: AgentBrowser, client: DecisionClient) -> None:
    settings = browser.config.agent
    records = RecordDiscoveryAgent(
        browser, client, settings.max_navigation_steps
    ).loop()
    if not records:
        logger.info("No matching records found")
        return

    seen: set[str] = set()
    if settings.max_pagination_pages <= 1:
        _emit_records(([record] for record in records), seen)
        logger.info("Extracted %d records from the first page", len(seen))
        return

    collection = _compile_records(browser, records)
    if collection is None:
        logger.warning("Could not compile the discovered collection for pagination")
        first_page = ([record] for record in records)
    else:
        first_page = (AriaSnapshot.read(row).items for row in collection.all())
    _emit_records(first_page, seen)
    logger.info("Extracted %d records from the first page", len(seen))
    if collection is None:
        return

    try:
        workflow = PaginationAgent(
            browser, client, settings.max_steps, collection
        ).loop()
    except NavigationBudgetExhausted as exc:
        logger.warning("%s", exc)
        return
    if workflow is None or workflow.action is None:
        return

    # Discovery has already advanced the listing to its second page.
    for page_number in range(2, settings.max_pagination_pages + 1):
        _emit_records((AriaSnapshot.read(row).items for row in collection.all()), seen)
        logger.info("Extracted %d records through page %d", len(seen), page_number)
        if page_number == settings.max_pagination_pages or not workflow.replay():
            break


def main() -> None:
    config = Config.load(Path(__file__).with_name("config.yml"))
    package_logger = logging.getLogger("crawlstr")
    package_logger.setLevel(config.log_level)
    handler = next(
        (handler for handler in package_logger.handlers if handler.name == "crawlstr"),
        None,
    )
    if handler is None:
        handler = logging.StreamHandler()
        handler.set_name("crawlstr")
        package_logger.addHandler(handler)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    package_logger.propagate = False
    with (
        DecisionClient.open(config.model) as client,
        AgentBrowser.open(config) as browser,
    ):
        finished = CookieAgent(browser, client, config.agent.max_steps).loop()
        logger.info("Cookie agent finished: %s", finished)
        if finished:
            _extract(browser, client)


if __name__ == "__main__":
    main()
