from __future__ import annotations

from collections import Counter, deque
from collections.abc import Iterable, Iterator

import yaml
from playwright.sync_api import Locator

RENDER_DEPTH = 2
REFERENCE_DEPTH = 1
MAX_CHILDREN = 12
MAX_LABEL_LENGTH = 180
MAX_TEXT_LENGTH = 120

CLICK_ROLES = {
    "button", "link", "checkbox", "radio", "menuitem", "menuitemcheckbox",
    "menuitemradio", "switch", "tab", "combobox", "option", "treeitem",
    "textbox", "searchbox", "slider", "spinbutton",
}
INSPECT_ROLES = {
    "region", "main", "banner", "navigation", "dialog", "alertdialog",
    "contentinfo", "complementary", "group", "list", "listitem", "listbox",
    "table", "tree", "grid", "row", "rowgroup", "menu", "menubar",
    "tabpanel", "form", "article", "combobox", "generic", "search",
}


def _snapshot(loc: Locator) -> list:
    return yaml.safe_load(loc.aria_snapshot()) or []



def role_summary(loc: Locator) -> str:
    pending = deque(_snapshot(loc))
    counts: Counter[str] = Counter()
    while pending:
        item = pending.popleft()
        if isinstance(item, dict):
            ((name, value),) = item.items()
            if isinstance(value, list):
                pending.extend(value)
        else:
            name = str(item)

        role = name.partition(" ")[0]
        if not role.startswith("/"):
            counts[role] += 1

    return ", ".join(
        f"{role} ({count})" if count > 1 else role
        for role, count in counts.items()
    )


def _children(loc: Locator) -> list[Locator]:
    return loc.locator(":scope > *").all()


def _split(
    loc: Locator,
    items: list,
) -> Iterator[tuple[object, Locator]]:
    if not items:
        return

    single = len(items) == 1

    for child in _children(loc):
        child_items = _snapshot(child)

        if single and child_items != items:
            continue

        yield from _split(child, child_items)

        if single:
            return

    if single:
        yield items[0], loc


def _preview_labels(items: list, *, reverse: bool = False) -> list[str]:
    pending = deque(reversed(items) if reverse else items)
    labels = []
    while pending and len(labels) < 4:
        item = pending.popleft()
        if isinstance(item, dict):
            ((name, value),) = item.items()
        else:
            name, value = str(item), None

        if isinstance(value, list):
            pending.extend(reversed(value) if reverse else value)

        role, _, label = name.partition(" ")
        if role == "text" and isinstance(value, str):
            label = value
        elif role not in {"heading", "link", "button", "menuitem", "tab", "region"} or not label.startswith('"'):
            continue
        else:
            label = name

        label = " ".join(label.split())[:80]
        if label and label not in labels:
            labels.append(label)

    return labels


def _preview(items: list) -> str:
    first = _preview_labels(items)
    if len(first) < 4:
        return "; ".join(first)

    head = first[:2]
    tail = [label for label in _preview_labels(items, reverse=True) if label not in head][:2]
    return "; ".join([*head, *reversed(tail)])


def _single_listitem_content(item: object) -> list | None:
    if isinstance(item, dict) and len(item) == 1:
        children = item.get("listitem")
        if isinstance(children, list) and len(children) == 1:
            return children
    return None


def _render(
    items: list,
    candidates: Iterable[tuple[object, Locator]],
    refs: dict[int, Locator],
    actions: dict[tuple[str, int], str],
    depth: int = 0,
    *,
    expanded: bool = False,
) -> list:
    matches: dict[int, Locator] = {}
    cursor = 0

    for item, loc in candidates:
        try:
            index = items.index(item, cursor)
        except ValueError:
            continue

        matches[index] = loc
        cursor = index + 1

        if cursor == len(items):
            break

    result = []

    for i, item in enumerate(items):
        if isinstance(item, dict):
            ((name, value),) = item.items()
        else:
            name, value = str(item), None

        loc = matches.get(i)
        role = name.partition(" ")[0]
        if role == "separator":
            continue

        # A list item containing one node adds no useful inspection level.
        # Resolve the actual child before dropping an actionable wrapper.
        single_child = _single_listitem_content(item)
        if single_child is not None:
            child_candidates = (
                [
                    candidate
                    for child in _children(loc)
                    for candidate in _split(child, _snapshot(child))
                    if candidate[0] == single_child[0]
                ]
                if loc is not None
                else []
            )
            if loc is None or child_candidates:
                result.extend(_render(single_child, child_candidates, refs, actions, depth))
                continue

        expanded_root = expanded and len(items) == 1
        clickable = role in CLICK_ROLES and "[disabled]" not in name
        inspectable = (
            role in INSPECT_ROLES
            and isinstance(value, list)
            and bool(value)
            and not expanded_root
        )

        name = " ".join(name.split())
        if len(name) > MAX_LABEL_LENGTH:
            name = name[: MAX_LABEL_LENGTH - 3] + "..."

        if loc is not None and (clickable or inspectable):
            ref = len(refs) + 1
            refs[ref] = loc.normalize()
            if clickable:
                actions["click", ref] = f"Click {name}"
            if inspectable:
                preview = _preview(value)
                description = f"Inspect {name}"
                if preview:
                    description += f"; contains: {preview}"
                actions["inspect", ref] = description
            name = f"{name} [ref={ref}]"

        if isinstance(value, list):
            if (
                role == "list"
                and depth >= REFERENCE_DEPTH
                and value
                and all(_single_listitem_content(child) is not None for child in value)
            ):
                preview = _preview(value)
                summary = f"{len(value)} items"
                if preview:
                    summary += f"; examples: {preview}"
                if inspectable and loc is not None:
                    summary += "; inspect for details"
                value = summary
            elif inspectable and loc is not None and len(value) > MAX_CHILDREN:
                value = f"{len(value)} child nodes hidden; inspect for details"
            elif value and depth < RENDER_DEPTH:
                child_candidates = (
                    (
                        candidate
                        for child in _children(loc)
                        for candidate in _split(child, _snapshot(child))
                    )
                    if loc is not None and depth < REFERENCE_DEPTH
                    else ()
                )

                value = _render(value, child_candidates, refs, actions, depth + 1)
            else:
                value = f"{len(value)} child nodes hidden" if value else None
        elif isinstance(value, str):
            value = " ".join(value.split())
            if len(value) > MAX_TEXT_LENGTH:
                value = value[: MAX_TEXT_LENGTH - 3] + "..."

        if not value and role in INSPECT_ROLES:
            value = "(empty)"

        result.append(name if value is None else {name: value})

    return result


def view(
    base: Locator,
    *,
    expanded: bool = False,
) -> tuple[str, dict[int, Locator], dict[tuple[str, int], str]]:
    refs: dict[int, Locator] = {}
    actions: dict[tuple[str, int], str] = {}
    items = _snapshot(base)
    result = _render(items, _split(base, items), refs, actions, expanded=expanded)

    return (
        yaml.safe_dump(
            result,
            sort_keys=False,
            allow_unicode=True,
            width=240,
        ),
        refs,
        actions,
    )
