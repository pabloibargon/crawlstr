from __future__ import annotations

from collections.abc import Iterable, Iterator

import yaml
from playwright.sync_api import Locator

RENDER_DEPTH = 2
REFERENCE_DEPTH = 1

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


def _render(
    items: list,
    candidates: Iterable[tuple[object, Locator]],
    refs: dict[int, Locator],
    actions: dict[tuple[str, int], str],
    depth: int = 0,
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
        clickable = role in CLICK_ROLES and "[disabled]" not in name
        inspectable = role in INSPECT_ROLES and isinstance(value, list) and bool(value)

        if loc is not None and (clickable or inspectable):
            ref = len(refs) + 1
            refs[ref] = loc.normalize()
            if clickable:
                actions["click", ref] = f"Click {name}"
            if inspectable:
                actions["inspect", ref] = f"Inspect {name}"
            name = f"{name} [ref={ref}]"

        if isinstance(value, list):
            if value and depth < RENDER_DEPTH:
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
                value = None

        result.append(name if value is None else {name: value})

    return result


def view(base: Locator) -> tuple[str, dict[int, Locator], dict[tuple[str, int], str]]:
    refs: dict[int, Locator] = {}
    actions: dict[tuple[str, int], str] = {}
    items = _snapshot(base)
    result = _render(items, _split(base, items), refs, actions)

    return (
        yaml.safe_dump(
            result,
            sort_keys=False,
            allow_unicode=True,
            width=120,
        ),
        refs,
        actions,
    )
