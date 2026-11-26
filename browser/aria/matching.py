"""Resolve snapshot nodes to DOM locators in their original order."""
from collections.abc import Iterable, Iterator

from playwright.sync_api import Locator

from .snapshots import HIDDEN_BLOCK, read_snapshot


def children(loc: Locator) -> list[Locator]:
    return loc.locator(":scope > *").all()


def split_nodes(
    loc: Locator,
    items: list,
    hidden_blocks: dict[str, list[list]] | None = None,
) -> Iterator[tuple[object, Locator]]:
    if not items:
        return
    if items == [HIDDEN_BLOCK]:
        # No need to resolve the individual descendants of an omitted record.
        yield HIDDEN_BLOCK, loc
        return

    single = len(items) == 1

    for child in children(loc):
        child_items = read_snapshot(child, hidden_blocks)

        if single and child_items != items:
            continue

        yield from split_nodes(child, child_items, hidden_blocks)

        if single:
            return

    if single:
        yield items[0], loc


def match_nodes(
    items: list, candidates: Iterable[tuple[object, Locator]],
) -> dict[int, Locator]:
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

    return matches
