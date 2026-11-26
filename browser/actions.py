"""Browser action vocabulary shared by the agents and view renderer."""
from typing import Literal

from playwright.sync_api import Locator
from pydantic import BaseModel

ActionVerb = Literal["click", "inspect", "reset", "search", "back"]


class AgentBrowserException(Exception):
    pass


class ElementNotClickable(AgentBrowserException):
    def __init__(self):
        super().__init__("The element could not be clicked. Try another element.")


class Action(BaseModel):
    verb: ActionVerb
    reference: int | None = None
    query: str | None = None


class FinishStatus(BaseModel):
    verb: Literal["finish"] = "finish"
    status: Literal["success", "not found", "failed"]


class Candidate(BaseModel):
    action: Action | FinishStatus
    description: str


def can_click(locator: Locator) -> bool:
    """A compiled target must resolve uniquely and be visible and enabled."""
    return locator.count() == 1 and locator.is_visible() and locator.is_enabled()
