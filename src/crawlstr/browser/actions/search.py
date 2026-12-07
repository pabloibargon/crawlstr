from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from playwright.sync_api import Error

from ..aria import AriaItem
from .action import Action, ActionException, TransitiveAction

if TYPE_CHECKING:
    from ..session import AgentBrowser


@dataclass
class SearchAction(TransitiveAction):
    changes_page = True

    query: str
    query_index: int = 1

    def describe(self) -> tuple[str, str]:
        return (
            f"search_{self.reference}_{self.query_index}",
            f"Search for {self.query!r} using {self.aria_item.name}",
        )

    @classmethod
    def is_target_item(cls, aria_item: AriaItem) -> bool:
        return (
            aria_item.role in {"textbox", "searchbox"}
            and "[disabled]" not in aria_item.name
        )

    def act(self) -> None:
        if not self.query:
            raise ValueError("Missing search query")
        try:
            self.locator.fill(self.query)
            self.locator.press("Enter")
        except Error as exc:
            raise ActionException("The search field could not be used.") from exc

    @classmethod
    def from_context(cls, session: AgentBrowser, **kwargs) -> list[Action]:
        result = []
        for reference, (aria_item, locator) in session.aria_snapshot.references.items():
            if cls.is_target_item(aria_item):
                result.extend(
                    cls(
                        session=session,
                        reference=reference,
                        aria_item=aria_item,
                        locator=locator,
                        query=query,
                        query_index=index,
                    )
                    for index, query in enumerate(kwargs["search_queries"], start=1)
                )
        return result
