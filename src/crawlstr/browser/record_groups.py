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


def record_groups(snapshot: AriaSnapshot, limit: int = 12) -> list[list[AriaItem]]:
    """Find repeated siblings with the same role and immediate child roles."""
    groups: list[list[AriaItem]] = []

    def visit(items: list[AriaItem]) -> None:
        siblings: dict[tuple[str, tuple[str, ...]], list[AriaItem]] = defaultdict(list)
        for item in items:
            role = item.role
            if role in CHROME_ROLES:
                continue
            child_roles = tuple(child.role for child in item.children)
            # Linked headings can identify records with no wrapper in the ARIA tree.
            if role in RECORD_ROLES or (role == "heading" and "link" in child_roles):
                siblings[role, child_roles].append(item)
            visit(item.children)
        groups.extend(group for group in siblings.values() if len(group) > 1)

    visit(snapshot.items)
    return sorted(groups, key=len, reverse=True)[:limit]
