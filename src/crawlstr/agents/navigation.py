import logging
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Generic, TypeVar

from ..ai.decision import DecisionClient
from ..browser import Action, AgentBrowser
from ..browser.actions import InspectAction
from ..browser.actions.action import ActionException, TransitiveAction
from ..browser.render import RenderedView

logger = logging.getLogger(__name__)
ReturnType = TypeVar("ReturnType")


class NavigationBudgetExhausted(RuntimeError):
    """Raised when an agent uses its step budget without reaching its goal."""


@dataclass
class NavigationHistoricalStep:
    url: str
    view: str
    action: Action
    error: ActionException | None

    @property
    def action_key(self) -> str:
        return self.action.describe()[0]


@dataclass
class NavigationAgent(ABC, Generic[ReturnType]):
    instructions: ClassVar[str]
    available_actions: ClassVar[frozenset[type[Action]]]

    browser: AgentBrowser
    client: DecisionClient
    max_steps: int
    attempts: list[NavigationHistoricalStep] = field(default_factory=list, init=False)

    def __post_init__(self):
        self.browser.set_available_actions(self.available_actions)

    @property
    @abstractmethod
    def goal(self) -> str:
        """The goal presented to the decision model."""

    @property
    @abstractmethod
    def search_queries(self) -> Sequence[str]:
        """The queries available to search actions."""

    @abstractmethod
    def finish(self) -> ReturnType:
        """Return a truthy result when the navigation goal has been reached."""

    def loop(self) -> ReturnType:
        logger.info("%s loop started", type(self).__name__)
        for step in range(self.max_steps):
            logger.debug("Step %d: checking completion", step + 1)
            result = self.finish()
            if result:
                logger.info("%s loop finished", type(self).__name__)
                return result
            url = self.browser.page.url
            view = self.browser.render()
            logger.debug("Selecting next action")
            action = self.next_action(view)
            logger.debug("Action selected")
            if action is None:
                logger.info(
                    "%s loop stopped with no available action", type(self).__name__
                )
                return result
            error = None
            logger.debug("Executing %s", action.describe())
            try:
                self.browser.act(action)
            except ActionException as exc:
                error = exc
                logger.warning("Action failed: %s", exc)
            logger.debug("Action execution finished")
            self.attempts.append(
                NavigationHistoricalStep(url, view.text, action, error)
            )
        result = self.finish()
        if result:
            logger.info("%s loop finished", type(self).__name__)
            return result
        logger.info("%s loop exhausted its step budget", type(self).__name__)
        raise NavigationBudgetExhausted(
            f"{type(self).__name__} exhausted its {self.max_steps}-step navigation budget"
        )

    def next_action(self, view: RenderedView | None = None) -> Action | None:
        if view is None:
            view = self.browser.render()
        failed = {
            attempt.action_key
            for attempt in self.attempts
            if attempt.error is not None
            and attempt.url == self.browser.page.url
            and attempt.view == view.text
        }
        candidates = {
            key: action
            for key, action in self.build_actions(view).items()
            if key not in failed
        }
        if not candidates:
            return None
        if len(candidates) == 1:
            return next(iter(candidates.values()))
        choice = self.client.decide(
            state={
                "goal": self.goal,
                "url": self.browser.page.url,
                "page": view.text,
            },
            criteria={key: action.describe()[1] for key, action in candidates.items()},
            instructions=self.instructions,
        )
        return candidates[choice]

    def build_actions(self, view: RenderedView) -> dict[str, Action]:
        result = {}
        roots = self.browser.aria_snapshot.items
        for action in sorted(
            self.available_actions, key=lambda action: action.__name__
        ):
            for candidate in action.from_context(
                session=self.browser,
                search_queries=self.search_queries,
            ):
                if (
                    isinstance(candidate, TransitiveAction)
                    and candidate.reference not in view.references
                ):
                    continue
                if (
                    isinstance(candidate, InspectAction)
                    and len(roots) == 1
                    and candidate.aria_item is roots[0]
                ):
                    continue
                key, _ = candidate.describe()
                result[key] = candidate

        return result
