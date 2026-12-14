from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Self

from playwright.sync_api import Locator

from ..aria import AriaItem, ElementReference

if TYPE_CHECKING:
    from ..session import AgentBrowser


class ActionException(Exception):
    pass


@dataclass
class Action(ABC):
    changes_page: ClassVar[bool] = False
    session: AgentBrowser

    def act(self) -> None:
        """acts on the session"""

    @abstractmethod
    def describe(self) -> tuple[str, str]:
        pass

    @classmethod
    def from_context(cls, session: AgentBrowser, **kwargs) -> list[Self]:
        return [cls(session=session)]


@dataclass
class TransitiveAction(Action, ABC):
    reference: ElementReference
    aria_item: AriaItem
    locator: Locator

    @classmethod
    def is_target_item(cls, aria_item: AriaItem) -> bool:
        """Whether this action can target an item in an ARIA snapshot."""
        return False

    @classmethod
    def from_context(cls, session: AgentBrowser, **kwargs) -> list[Self]:
        result = []
        for reference, (aria_item, locator) in session.aria_snapshot.references.items():
            if cls.is_target_item(aria_item):
                result.append(
                    cls(
                        session=session,
                        reference=reference,
                        aria_item=aria_item,
                        locator=locator,
                    )
                )
        return result
