"""ARIA snapshot reading, compression and model-facing summaries."""
from collections import Counter, deque

import yaml
from playwright.sync_api import Locator

MAX_CHILDREN = 12
HIDDEN_BLOCK = "Repeated information block hidden"


def _item_name(item: object) -> str:
    return next(iter(item)) if isinstance(item, dict) else str(item)


def _appears_once(items: list, block: list) -> bool:
    matches = 0
    pending = [items]
    while pending:
        siblings = pending.pop()
        for index, item in enumerate(siblings):
            if siblings[index:index + len(block)] == block:
                matches += 1
                if matches > 1:
                    return False
            if isinstance(item, dict):
                children = next(iter(item.values()))
                if isinstance(children, list):
                    pending.append(children)
    return matches == 1


def hidden_block_snapshots(body: Locator, groups: list[list[Locator]]) -> dict[str, list[list]]:
    large = [group for group in groups if len(group) > MAX_CHILDREN]
    if not large:
        return {}

    # Preserve representative records and omit only exact, unambiguous matches.
    kept = {str(locator) for group in large for locator in (group[0], group[-1])}
    omitted = {str(locator): locator for group in large for locator in group[1:-1]
               if str(locator) not in kept}
    page_items = read_snapshot(body)
    hidden = {}
    for locator in omitted.values():
        block = yaml.safe_load(locator.aria_snapshot(timeout=1000)) or []
        if block and _appears_once(page_items, block):
            hidden.setdefault(_item_name(block[0]), []).append(block)
    return hidden


def _compress(items: list, hidden_blocks: dict[str, list[list]]) -> list:
    result = []
    index = 0
    while index < len(items):
        item = items[index]
        block = next((block for block in hidden_blocks.get(_item_name(item), ())
                      if items[index:index + len(block)] == block), None)
        if block is not None:
            result.append(HIDDEN_BLOCK)
            index += len(block)
            continue
        if isinstance(item, dict):
            ((name, value),) = item.items()
            if isinstance(value, list):
                item = {name: _compress(value, hidden_blocks)}
        result.append(item)
        index += 1
    return result


def read_snapshot(loc: Locator, hidden_blocks: dict[str, list[list]] | None = None) -> list:
    items = yaml.safe_load(loc.aria_snapshot()) or []
    return _compress(items, hidden_blocks) if hidden_blocks else items



def role_summary(loc: Locator) -> str:
    pending = deque(read_snapshot(loc))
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


def preview(items: list) -> str:
    first = _preview_labels(items)
    if len(first) < 4:
        return "; ".join(first)

    head = first[:2]
    tail = [label for label in _preview_labels(items, reverse=True) if label not in head][:2]
    return "; ".join([*head, *reversed(tail)])
