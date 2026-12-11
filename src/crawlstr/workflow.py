"""Capture, serialize, and replay browser workflows."""

import json
import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, fields
from hashlib import sha256
from pathlib import Path
from typing import Any

from playwright.sync_api import Error, Locator

from .agents.cookies import CookieAgent
from .agents.navigation import NavigationBudgetExhausted, NavigationHistoricalStep
from .agents.pagination import CompiledPagination, PaginationAgent
from .agents.records import RecordDiscoveryAgent
from .ai.decision import DecisionClient
from .browser import AgentBrowser
from .browser.actions import ClickAction, SearchAction
from .browser.actions.action import TransitiveAction
from .browser.aria import AriaItem, ElementReference
from .browser.collection import iter_record_rows
from .config import AgentConfig, Config

logger = logging.getLogger(__name__)
InteractiveAction = ClickAction | SearchAction
ACTION_TYPES = {action.__name__: action for action in (ClickAction, SearchAction)}
EmitPage = Callable[[int, Iterable[list[AriaItem]]], None]
EmitRecord = Callable[[AgentBrowser, list[AriaItem]], None]
_EmitBrowserPage = Callable[[AgentBrowser, int, Iterable[list[AriaItem]]], None]


class WorkflowError(RuntimeError):
    pass


def _selector(locator: Locator) -> str:
    # Playwright's Python API exposes the normalized locator but not its selector.
    # Keep the actual selector chain, including filters, instead of evaluating code.
    return locator._impl_obj._selector


@dataclass(frozen=True)
class WorkflowAction:
    selector: str
    action_type: str
    kwargs: dict[str, Any]

    @classmethod
    def from_action(cls, action: InteractiveAction) -> "WorkflowAction":
        own_fields = set(fields(type(action))).difference(fields(TransitiveAction))
        return cls(
            _selector(action.locator),
            type(action).__name__,
            {field.name: getattr(action, field.name) for field in own_fields},
        )

    @classmethod
    def from_history(
        cls,
        attempts: Sequence[NavigationHistoricalStep],
    ) -> tuple["WorkflowAction", ...]:
        return tuple(
            cls.from_action(step.action)
            for step in attempts
            if step.error is None and isinstance(step.action, InteractiveAction)
        )

    def bind(self, browser: AgentBrowser) -> InteractiveAction:
        target_class = ACTION_TYPES.get(self.action_type)
        if target_class is None:
            raise WorkflowError(f"Unknown workflow action {self.action_type!r}")
        locator = browser.page.locator(self.selector)
        # Replay resolves the selector directly, outside the agent's numbered view.
        return target_class(
            session=browser,
            reference=ElementReference(0),
            aria_item=AriaItem(""),
            locator=locator,
            **self.kwargs,
        )


@dataclass(frozen=True)
class Workflow:
    start_url: str
    cookies: tuple[WorkflowAction, ...]
    listing: tuple[WorkflowAction, ...]
    collection_selector: str
    pagination: WorkflowAction | None
    pagination_changes_path: bool = False

    @classmethod
    def capture(
        cls,
        start_url: str,
        cookies: Sequence[NavigationHistoricalStep],
        listing: Sequence[NavigationHistoricalStep],
        collection: Locator,
        pagination: CompiledPagination | None,
    ) -> "Workflow":
        """Capture the actions and selectors learned during discovery."""
        next_click = pagination.action if pagination is not None else None
        return cls(
            start_url=start_url,
            cookies=WorkflowAction.from_history(cookies),
            listing=WorkflowAction.from_history(listing),
            collection_selector=_selector(collection),
            pagination=WorkflowAction.from_action(next_click) if next_click else None,
            pagination_changes_path=pagination is not None and pagination.changes_path,
        )

    def prepare(self, browser: AgentBrowser) -> CompiledPagination:
        """Reach the listing in a session open at the saved start URL."""
        browser.capture_snapshots = False
        for step in (*self.cookies, *self.listing):
            browser.act(step.bind(browser))
        collection = browser.page.locator(self.collection_selector)
        try:
            collection.first.wait_for(state="visible")
        except Error as exc:
            raise WorkflowError(
                "The saved collection locator found no visible records"
            ) from exc
        if self.pagination is None:
            return CompiledPagination(None, collection)
        action = self.pagination.bind(browser)
        if not isinstance(action, ClickAction):
            raise WorkflowError("Saved pagination requires a click action")
        return CompiledPagination(action, collection, self.pagination_changes_path)


@dataclass
class WorkflowStore:
    root_path: Path = Path("workflows/")

    def __post_init__(self):
        self.root_path.mkdir(exist_ok=True, parents=True)

    def _workflow_path(self, config: AgentConfig) -> Path:
        key = (
            config.start_url,
            config.description,
            config.record_definition,
            config.record_exclusions or None,
            config.search_queries,
        )
        digest = sha256(json.dumps(key, ensure_ascii=False).encode("utf-8")).hexdigest()
        return self.root_path / f"{digest}.json"

    def load_workflow(self, config: AgentConfig) -> Workflow | None:
        path = self._workflow_path(config)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return Workflow(
            start_url=data["start_url"],
            cookies=tuple(WorkflowAction(**action) for action in data["cookies"]),
            listing=tuple(WorkflowAction(**action) for action in data["listing"]),
            collection_selector=data["collection_selector"],
            pagination=(
                WorkflowAction(**data["pagination"])
                if data["pagination"] is not None
                else None
            ),
            pagination_changes_path=data["pagination_changes_path"],
        )

    def save_workflow(self, config: AgentConfig, workflow: Workflow) -> None:
        path = self._workflow_path(config)
        path.write_text(
            json.dumps(asdict(workflow), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.info("Saved workflow for %s to %s", config.start_url, path)


def _extract(
    browser: AgentBrowser,
    client: DecisionClient,
    cookies: CookieAgent,
    store: WorkflowStore,
    emit_page: _EmitBrowserPage,
) -> None:
    settings = browser.config.agent
    discovery = RecordDiscoveryAgent(browser, client, settings.max_navigation_steps)
    records = discovery.loop()
    if not records:
        logger.info("No matching records found")
        return

    collection = discovery.compile_collection(records)
    if collection is None:
        logger.warning("Could not compile the discovered collection for replay")
        emit_page(browser, 1, ([record] for record in records))
        return
    emit_page(browser, 1, iter_record_rows(collection))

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
    if pagination is not None and pagination.action is not None:
        logger.info("Discovered pagination action %s", pagination.action.describe()[1])
        # Discovery already opened page two.
        for page_number, rows in pagination.iter_pages(
            2, settings.max_pagination_pages
        ):
            emit_page(browser, page_number, rows)


def _replay(config: Config, store: WorkflowStore, emit_page: _EmitBrowserPage) -> bool:
    workflow = store.load_workflow(config.agent)
    if workflow is None or workflow.pagination is None:
        logger.info("No reusable workflow for %s", config.agent.start_url)
        return False

    logger.info("Replaying the saved workflow for %s", config.agent.start_url)
    with AgentBrowser.open(config, capture_snapshots=False) as browser:
        pagination = workflow.prepare(browser)
        for page_number, rows in pagination.iter_pages(
            1, config.agent.max_pagination_pages
        ):
            emit_page(browser, page_number, rows)
    logger.info("Finished replaying the saved workflow for %s", config.agent.start_url)
    return True


def run_crawl(
    config: Config,
    emit_page: EmitPage | None = None,
    *,
    emit_record: EmitRecord | None = None,
) -> None:
    """Replay or discover a workflow. Consume rows during the emit_page call."""
    store = WorkflowStore()

    def emit(
        browser: AgentBrowser, page_number: int, rows: Iterable[list[AriaItem]]
    ) -> None:
        if emit_page is not None:
            rows = list(rows)
            emit_page(page_number, rows)
        if emit_record is not None:
            for row in rows:
                emit_record(browser, row)

    if _replay(config, store, emit):
        return
    logger.info("Starting workflow discovery for %s", config.agent.start_url)
    with (
        DecisionClient.open(config.model) as client,
        AgentBrowser.open(config) as browser,
    ):
        cookies = CookieAgent(browser, client, config.agent.max_steps)
        finished = cookies.loop()
        if finished:
            _extract(browser, client, cookies, store, emit)
