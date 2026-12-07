"""Capture, serialize, and replay browser workflows."""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields
from hashlib import sha256
from pathlib import Path
from typing import Any

from playwright.sync_api import Error, Locator

from .agents.navigation import NavigationHistoricalStep
from .agents.pagination import CompiledPagination
from .browser import AgentBrowser
from .browser.actions import ClickAction, SearchAction
from .browser.actions.action import TransitiveAction
from .browser.aria import AriaItem, ElementReference
from .config import AgentConfig

InteractiveAction = ClickAction | SearchAction
ACTION_TYPES = {action.__name__: action for action in (ClickAction, SearchAction)}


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
    pagination_learned: bool = True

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
            pagination_learned=pagination is not None,
        )

    def prepare(self, browser: AgentBrowser) -> CompiledPagination:
        """Reach the listing in a session open at the saved start URL."""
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
            pagination_learned=data.get("pagination_learned", True),
        )

    def save_workflow(self, config: AgentConfig, workflow: Workflow) -> None:
        path = self._workflow_path(config)
        path.write_text(
            json.dumps(asdict(workflow), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
