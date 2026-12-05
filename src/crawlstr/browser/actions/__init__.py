from .action import Action
from .click import ClickAction
from .inspect import InspectAction
from .reset import ResetAction
from .search import SearchAction

DEFAULT_ACTION_SET: frozenset[type[Action]] = frozenset(
    {ClickAction, InspectAction, SearchAction, ResetAction}
)

__all__ = [
    "Action",
    "ClickAction",
    "InspectAction",
    "ResetAction",
    "SearchAction",
    "DEFAULT_ACTION_SET",
]
