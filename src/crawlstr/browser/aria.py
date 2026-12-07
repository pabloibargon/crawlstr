"""This module parses aria_snapshots produced by playwright and
maps aria items to locators"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from typing import NewType, TypeAlias

import yaml
from playwright.sync_api import Locator

RawAriaItem: TypeAlias = str | dict[str, list["RawAriaItem"] | str]
RawAriaSnapshot = list[RawAriaItem]
ElementReference = NewType("ElementReference", int)

AriaItemKey: TypeAlias = tuple[str, str | None, tuple["AriaItemKey", ...]]

REFERENCE_DEPTH = 1
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AriaItem:
    name: str
    value: str | None = None
    children: list["AriaItem"] = field(default_factory=list)

    @classmethod
    def from_raw(cls, raw: RawAriaItem) -> "AriaItem":
        match raw:
            case str():
                return cls(name=raw)
            case dict():
                name, value = next(iter(raw.items()))
                if isinstance(value, list):
                    return cls(
                        name=name,
                        children=[cls.from_raw(child) for child in value],
                    )
                return cls(name=name, value=value)

    @property
    def role(self) -> str:
        return self.name.partition(" ")[0]

    @property
    def key(self) -> AriaItemKey:
        return (self.name, self.value, tuple(child.key for child in self.children))

    @property
    def is_flattenable(self) -> bool:
        return self.name == "listitem" and len(self.children) == 1


def _snapshot(loc: Locator) -> RawAriaSnapshot:
    return yaml.safe_load(loc.aria_snapshot()) or []


def _children(loc: Locator) -> list[Locator]:
    return loc.locator(":scope > *").all()


def _flat_children(base: Locator) -> Callable[[Locator], list[Locator]]:
    """Read the DOM structure once so child locators can share one base."""
    tree = base.evaluate("""root => {
        let hasShadowRoot = false;
        function walk(element) {
            hasShadowRoot ||= Boolean(element.shadowRoot);
            return Array.from(element.children, walk);
        }
        const tree = walk(root);
        return hasShadowRoot ? null : tree;
    }""")
    if tree is None:
        return _children

    positions = {base: ("", tree)}

    def children(loc: Locator) -> list[Locator]:
        path, nodes = positions[loc]
        result = []
        for index, node in enumerate(nodes, start=1):
            child_path = f"{path} > :nth-child({index})"
            child = base.locator(f"css:light=:scope{child_path}")
            positions[child] = (child_path, node)
            result.append(child)
        return result

    return children


def _reduce(loc: Locator, children: Callable[[Locator], list[Locator]]) -> Locator:
    """Find the deepest first descendant with the same snapshot."""
    snapshot = _snapshot(loc)
    while snapshot:
        child = next(
            (child for child in children(loc) if _snapshot(child) == snapshot), None
        )
        if child is None:
            break
        loc = child
    return loc


@dataclass(frozen=True)
class AriaSnapshot:
    items: list[AriaItem]
    references: dict[ElementReference, tuple[AriaItem, Locator]]

    @cached_property
    def _item_to_reference_map(self) -> dict[int, ElementReference]:
        """Using internal python id"""
        return {id(item): reference for reference, (item, _) in self.references.items()}

    def get_reference_for_item(self, item: AriaItem) -> ElementReference | None:
        return self._item_to_reference_map.get(id(item))

    @classmethod
    def read(cls, base: Locator) -> "AriaSnapshot":
        """Read the ARIA tree without resolving action references."""
        return cls([AriaItem.from_raw(item) for item in _snapshot(base)], {})

    @classmethod
    def from_locator(
        cls,
        base: Locator,
    ) -> "AriaSnapshot":
        # get the full snapshot anyway so that element summary can exhaust budget
        logger.debug("Reading ARIA snapshot from %s", base)
        items = cls.read(base).items
        logger.debug("Read ARIA snapshot; resolving references")
        references = cls.resolve_references(base, items)
        logger.debug("Resolved %d references", len(references))
        return cls(items, references)

    @staticmethod
    def resolve_references(
        base: Locator,
        aria_snapshot: list[AriaItem],
        max_depth: int = REFERENCE_DEPTH,
        current_depth: int = 0,
        *,
        children: Callable[[Locator], list[Locator]] | None = None,
    ) -> dict[ElementReference, tuple[AriaItem, Locator]]:
        """Match ARIA items to DOM locators in document order."""
        if children is None:
            children = _flat_children(base)
        # Equal siblings are matched in document order within their parent.
        targets: dict[AriaItemKey, list[AriaItem]] = {}
        candidates = [base] if current_depth == 0 else list(reversed(children(base)))

        for item in aria_snapshot:
            targets.setdefault(item.key, []).append(item)

        references = {}
        next_reference = 1

        while candidates and targets:
            # pop to traverse children depth first in document order
            candidate = candidates.pop()
            snapshot = _snapshot(candidate)
            if not snapshot:
                continue
            if len(snapshot) > 1:
                candidates.extend(reversed(children(candidate)))
                continue
            # has a single item
            key = AriaItem.from_raw(snapshot[0]).key
            if (match := targets.get(key)) is None:
                continue
            item = match.pop(0)
            if not match:
                targets.pop(key)
            # reduce the locator
            child = _reduce(candidate, children)
            # record reference
            references[ElementReference(next_reference)] = (item, child.normalize())
            next_reference += 1
            # possibly add more targets
            if item.children and (current_depth < max_depth or item.is_flattenable):
                inner_references = AriaSnapshot.resolve_references(
                    child,
                    aria_snapshot=item.children,
                    max_depth=max_depth,
                    current_depth=current_depth + int(not item.is_flattenable),
                    children=children,
                )
                references.update(
                    {
                        ElementReference(k + next_reference - 1): v
                        for k, v in inner_references.items()
                    }
                )
                next_reference += len(inner_references)

        return references
