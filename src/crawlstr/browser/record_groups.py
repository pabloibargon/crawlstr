from collections import defaultdict

from .aria import AriaItem, AriaSnapshot

RECORD_ROLES = {
    "article",
    "button",
    "generic",
    "group",
    "link",
    "listitem",
    "region",
    "row",
}
CHROME_ROLES = {"banner", "contentinfo", "menu", "menubar", "navigation"}


class FlatRecord(AriaItem):
    """A record whose fields are siblings in the accessibility tree."""

    @property
    def anchor(self) -> AriaItem:
        return self.children[-1]


def _flat_groups(items: list[AriaItem]) -> list[list[FlatRecord]]:
    groups: list[list[FlatRecord]] = []
    records: list[FlatRecord] = []
    previous_end = 0

    for index, item in enumerate(items):
        if item.role != "heading":
            continue

        link_index = index + 1
        while link_index < len(items) and items[link_index].role in {
            "text",
            "paragraph",
        }:
            link_index += 1
        if link_index == len(items) or not any(
            description.value or description.children
            for description in items[index + 1 : link_index]
        ):
            continue
        link = items[link_index]
        if (
            link.role != "link"
            or link.name == "link"
            or not any(child.role == "/url" for child in link.children)
        ):
            continue

        start = index
        # A compact label and an image can precede the heading in each card.
        if start > previous_end and items[start - 1].role == "text":
            start -= 1
        if start > previous_end and items[start - 1].role == "img":
            start -= 1
        if start != previous_end:
            if len(records) > 1:
                groups.append(records)
            records = []
        previous_end = link_index + 1
        records.append(FlatRecord("group", children=items[start:previous_end]))

    if len(records) > 1:
        groups.append(records)
    return groups


def record_groups(snapshot: AriaSnapshot, limit: int = 12) -> list[list[AriaItem]]:
    """Find repeated record containers and contiguous sequences of record fields."""
    groups: list[list[AriaItem]] = []

    def visit(items: list[AriaItem]) -> None:
        flat = _flat_groups(items)
        anchors = {id(record.anchor) for group in flat for record in group}
        groups.extend(list(group) for group in flat)
        siblings: dict[tuple[str, tuple[str, ...]], list[AriaItem]] = defaultdict(list)
        for item in items:
            role = item.role
            if role in CHROME_ROLES or id(item) in anchors:
                continue
            child_roles = tuple(child.role for child in item.children)
            # Linked headings can identify records with no wrapper in the ARIA tree.
            if role in RECORD_ROLES or (role == "heading" and "link" in child_roles):
                siblings[role, child_roles].append(item)
            visit(item.children)
        groups.extend(group for group in siblings.values() if len(group) > 1)

    visit(snapshot.items)
    return sorted(
        groups,
        key=lambda group: (isinstance(group[0], FlatRecord), len(group)),
        reverse=True,
    )[:limit]
