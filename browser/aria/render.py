"""Render a compact, actionable ARIA view without changing node order."""
from collections.abc import Iterable
from dataclasses import dataclass

import yaml
from playwright.sync_api import Locator

from ..actions import Action, Candidate, Click, Inspect
from .matching import children, match_nodes, split_nodes
from .snapshots import HIDDEN_BLOCK, MAX_CHILDREN, preview, read_snapshot

RENDER_DEPTH = 2
REFERENCE_DEPTH = 1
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
    actions: dict[str, Candidate[Action]],
    depth: int = 0,
    *,
    expanded: bool = False,
    hidden_blocks: dict[str, list[list]] | None = None,
) -> list:
    matches = match_nodes(items, candidates)

    result = []

    hidden_count = 0
    for i, item in enumerate(items):
        if item == HIDDEN_BLOCK:
            hidden_count += 1
            if i + 1 == len(items) or items[i + 1] != HIDDEN_BLOCK:
                result.append(f"{hidden_count} repeated information blocks hidden")
                hidden_count = 0
            continue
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
                    for child in children(loc)
                    for candidate in split_nodes(child, read_snapshot(child, hidden_blocks), hidden_blocks)
                    if candidate[0] == single_child[0]
                ]
                if loc is not None
                else []
            )
            if loc is None or child_candidates:
                result.extend(_render(single_child, child_candidates, refs, actions, depth,
                                      hidden_blocks=hidden_blocks))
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
        # ARIA snapshots put the accessible name in quotes after the role.
        _, _, attributes = name.partition(" ")
        accessible_name = attributes[1:attributes.rfind('"')] if attributes.startswith('"') else None
        if len(name) > MAX_LABEL_LENGTH:
            name = name[: MAX_LABEL_LENGTH - 3] + "..."

        if loc is not None and (clickable or inspectable):
            ref = len(refs) + 1
            refs[ref] = loc.normalize()
            if clickable:
                actions[f"click_{ref}"] = Candidate(Click(ref, role, accessible_name), f"Click {name}")
            if inspectable:
                summary_preview = preview(value)
                description = f"Inspect {name}"
                if summary_preview:
                    description += f"; contains: {summary_preview}"
                actions[f"inspect_{ref}"] = Candidate(Inspect(ref), description)
            name = f"{name} [ref={ref}]"

        if isinstance(value, list):
            if (
                role == "list"
                and depth >= REFERENCE_DEPTH
                and value
                and all(_single_listitem_content(child) is not None for child in value)
            ):
                summary_preview = preview(value)
                summary = f"{len(value)} items"
                if summary_preview:
                    summary += f"; examples: {summary_preview}"
                if inspectable and loc is not None:
                    summary += "; inspect for details"
                value = summary
            elif inspectable and loc is not None and len(value) > MAX_CHILDREN:
                value = f"{len(value)} child nodes hidden; inspect for details"
            elif value and depth < RENDER_DEPTH:
                child_candidates = (
                    (
                        candidate
                        for child in children(loc)
                        for candidate in split_nodes(child, read_snapshot(child, hidden_blocks), hidden_blocks)
                    )
                    if loc is not None and depth < REFERENCE_DEPTH
                    else ()
                )

                value = _render(value, child_candidates, refs, actions, depth + 1,
                                hidden_blocks=hidden_blocks)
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


@dataclass(frozen=True)
class RenderedView:
    text: str
    references: dict[int, Locator]
    actions: dict[str, Candidate[Action]]


def render_view(
    base: Locator,
    *,
    expanded: bool = False,
    hidden_blocks: dict[str, list[list]] | None = None,
) -> RenderedView:
    refs: dict[int, Locator] = {}
    actions: dict[str, Candidate[Action]] = {}
    items = read_snapshot(base, hidden_blocks)
    result = _render(
        items, split_nodes(base, items, hidden_blocks), refs, actions,
        expanded=expanded, hidden_blocks=hidden_blocks,
    )

    return RenderedView(
        text=yaml.safe_dump(
            result,
            sort_keys=False,
            allow_unicode=True,
            width=240,
        ),
        references=refs,
        actions=actions,
    )
