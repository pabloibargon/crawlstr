"""Browser action vocabulary shared by the agents and view renderer."""
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar

from playwright.sync_api import Locator


class AgentBrowserException(Exception):
    pass


@dataclass(frozen=True)
class Click:
    reference: int
    role: str = ""
    name: str | None = None

    @property
    def is_named_link(self) -> bool:
        return self.role == "link" and self.name is not None


@dataclass(frozen=True)
class Inspect:
    reference: int


@dataclass(frozen=True)
class Search:
    reference: int
    query: str


@dataclass(frozen=True)
class Reset:
    pass


Action = Click | Inspect | Search | Reset


@dataclass(frozen=True)
class FinishStatus:
    status: Literal["success", "not found", "failed"]


Choice = TypeVar("Choice", covariant=True)


@dataclass(frozen=True)
class Candidate(Generic[Choice]):
    action: Choice
    description: str


def can_click(locator: Locator) -> bool:
    """A compiled target must resolve uniquely and be visible and enabled."""
    return locator.count() == 1 and locator.is_visible() and locator.is_enabled()
