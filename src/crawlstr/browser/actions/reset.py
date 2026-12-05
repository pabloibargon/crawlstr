from dataclasses import dataclass

from ..aria import AriaSnapshot
from .action import Action


@dataclass
class ResetAction(Action):
    def describe(self) -> tuple[str, str]:
        return "reset", "Return to the full page view."

    def act(self) -> None:
        self.session.aria_snapshot = AriaSnapshot.from_locator(
            self.session.page.locator("body")
        )
