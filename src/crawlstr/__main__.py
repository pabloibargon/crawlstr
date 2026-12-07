import json
import logging
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path

from playwright.sync_api import Locator

from .agents.cookies import CookieAgent
from .agents.navigation import NavigationBudgetExhausted
from .agents.pagination import CompiledPagination, PaginationAgent
from .agents.records import RecordDiscoveryAgent
from .browser import AgentBrowser
from .browser.actions.action import ActionException
from .browser.aria import AriaItem, AriaSnapshot
from .browser.collection import compile_aria_collection
from .browser.record_groups import record_groups
from .config import Config
from .decision import DecisionClient
from .workflow import Workflow, WorkflowError, WorkflowStore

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


def _emit_pages(
    pagination: CompiledPagination,
    seen: set[str],
    first_page: int,
    max_pages: int,
) -> None:
    for page_number in range(first_page, max_pages + 1):
        _emit_records(
            (AriaSnapshot.read(row).items for row in pagination.collection.all()), seen
        )
        logger.info("Extracted %d records through page %d", len(seen), page_number)
        if page_number == max_pages or not pagination.replay():
            break


def _extract(
    browser: AgentBrowser,
    client: DecisionClient,
    cookies: CookieAgent,
    store: WorkflowStore,
) -> None:
    settings = browser.config.agent
    discovery = RecordDiscoveryAgent(browser, client, settings.max_navigation_steps)
    records = discovery.loop()
    if not records:
        logger.info("No matching records found")
        return

    seen: set[str] = set()
    collection = _compile_records(browser, records)
    if collection is None:
        logger.warning("Could not compile the discovered collection for replay")
        first_page = ([record] for record in records)
    else:
        first_page = (AriaSnapshot.read(row).items for row in collection.all())
    _emit_records(first_page, seen)
    logger.info("Extracted %d records from the first page", len(seen))
    if collection is None:
        return

    pagination = None
    if settings.max_pagination_pages > 1:
        try:
            pagination = PaginationAgent(
                browser, client, settings.max_steps, collection
            ).loop()
        except NavigationBudgetExhausted as exc:
            logger.warning("%s", exc)
            return
        if pagination is None:
            return

    workflow = Workflow.capture(
        settings.start_url, cookies.attempts, discovery.attempts, collection, pagination
    )
    store.save_workflow(settings, workflow)
    logger.info("Saved workflow for %s", settings.start_url)
    if pagination is not None and pagination.action is not None:
        # Discovery already opened page two.
        _emit_pages(pagination, seen, 2, settings.max_pagination_pages)


def _replay(config: Config, store: WorkflowStore) -> bool:
    try:
        workflow = store.load_workflow(config.agent)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        logger.warning("Could not load saved workflow: %s", exc)
        return False
    max_pages = max(1, config.agent.max_pagination_pages)
    if workflow is None or (max_pages > 1 and not workflow.pagination_learned):
        return False

    with AgentBrowser.open(config) as browser:
        try:
            pagination = workflow.prepare(browser)
        except (WorkflowError, ActionException, TypeError) as exc:
            logger.warning("Could not replay saved workflow: %s", exc)
            return False
        _emit_pages(pagination, set(), 1, max_pages)
    return True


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
    store = WorkflowStore()
    if _replay(config, store):
        return
    with (
        DecisionClient.open(config.model) as client,
        AgentBrowser.open(config) as browser,
    ):
        cookies = CookieAgent(browser, client, config.agent.max_steps)
        finished = cookies.loop()
        logger.info("Cookie agent finished: %s", finished)
        if finished:
            _extract(browser, client, cookies, store)


if __name__ == "__main__":
    main()
