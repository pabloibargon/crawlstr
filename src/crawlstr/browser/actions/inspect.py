from dataclasses import dataclass

from ..aria import AriaItem, AriaSnapshot
from .action import TransitiveAction

INSPECT_ROLES = {
    "region",
    "main",
    "banner",
    "navigation",
    "dialog",
    "alertdialog",
    "contentinfo",
    "complementary",
    "group",
    "list",
    "listitem",
    "listbox",
    "table",
    "tree",
    "grid",
    "row",
    "rowgroup",
    "menu",
    "menubar",
    "tabpanel",
    "form",
    "article",
    "combobox",
    "generic",
    "search",
}


@dataclass
class InspectAction(TransitiveAction):

    def describe(self) -> tuple[str, str]:
        description = f"Inspect {self.aria_item.name}"
        examples = self.session.renderer.examples(self.aria_item)
        if examples:
            description += f"; contains: {'; '.join(examples)}"
        return f"inspect_{self.reference}", description

    @classmethod
    def is_target_item(cls, aria_item: AriaItem) -> bool:
        return aria_item.role in INSPECT_ROLES and bool(aria_item.children)

    def act(self) -> None:
        self.session.aria_snapshot = AriaSnapshot.from_locator(self.locator)
