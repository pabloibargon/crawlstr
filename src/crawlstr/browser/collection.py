from collections.abc import Iterator, Sequence
from contextlib import ExitStack

from playwright.sync_api import Error, Locator

from .aria import AriaItem, AriaSnapshot
from .js import load
from .record_groups import FlatRecord


def iter_record_rows(collection: Locator) -> Iterator[list[AriaItem]]:
    for row in collection.all():
        yield AriaSnapshot.read(row).items


def _compile_collection(members: Sequence[Locator]) -> Locator | None:
    """Compile observed siblings into a locator that matches them exactly in order."""
    if not members:
        return None

    with ExitStack() as stack:
        elements = []
        for member in members:
            element = member.element_handle()
            stack.callback(element.dispose)
            elements.append(element)

        structure = elements[0].evaluate(load("collection_selectors"), elements)
        if structure is None:
            return None

        roots = list(members)
        for index, depth in enumerate(structure["depths"]):
            if depth:
                roots[index] = roots[index].locator("xpath=" + "/".join([".."] * depth))
                elements[index] = roots[index].element_handle()
                stack.callback(elements[index].dispose)

        parent = roots[0].locator("xpath=..").normalize()
        if parent.count() != 1:
            return None

        for selector in structure["selectors"]:
            collection = parent.locator(selector).filter(visible=True)
            if collection.evaluate_all(load("same_collection_members"), elements):
                return collection

    return None


def _group_path(items: list[AriaItem], member_ids: set[int]) -> list[AriaItem] | None:
    if member_ids <= {id(item) for item in items}:
        return []
    for item in items:
        path = _group_path(item.children, member_ids)
        if path is not None:
            return [item, *path]
    return None


def _resolve_items(
    scope: Locator,
    siblings: list[AriaItem],
    items: Sequence[AriaItem],
    locators: dict[int, Locator],
    *,
    depth: int,
) -> list[Locator]:
    missing_keys = {item.key for item in items if id(item) not in locators}
    if missing_keys:
        # Keep matching siblings so identical records retain their positions.
        targets = [item for item in siblings if item.key in missing_keys]
        references = AriaSnapshot.resolve_references(
            scope,
            targets,
            max_depth=depth,
            current_depth=depth,
        )
        locators.update((id(item), locator) for item, locator in references.values())
    return [locators[id(item)] for item in items if id(item) in locators]


def compile_aria_collection(
    base: Locator,
    snapshot: AriaSnapshot,
    group: Sequence[AriaItem],
) -> Locator | None:
    """Compile the selected records from their sibling anchors in the snapshot."""
    group = [item.anchor if isinstance(item, FlatRecord) else item for item in group]
    member_ids = {id(item) for item in group}
    if not group or len(member_ids) != len(group):
        return None
    path = _group_path(snapshot.items, member_ids)
    if path is None:
        return None

    scope = base
    siblings = snapshot.items
    locators = {id(item): locator for item, locator in snapshot.references.values()}

    try:
        if AriaSnapshot.read(base).items != snapshot.items:
            return None
        for depth, parent in enumerate(path):
            matches = _resolve_items(scope, siblings, [parent], locators, depth=depth)
            if not matches:
                return None
            scope, siblings = matches[0], parent.children
        members = _resolve_items(scope, siblings, group, locators, depth=len(path))
        if len(members) == len(group):
            return _compile_collection(members)
    except Error:
        return None
    return None
