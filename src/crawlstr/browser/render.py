"""This module concerns the presentation of an aria snapshot
to be used by a model as well as the corresponding actions"""

from collections import deque
from dataclasses import dataclass
from functools import cached_property

import yaml

from .actions import DEFAULT_ACTION_SET, Action
from .actions.action import TransitiveAction
from .aria import AriaItem, AriaSnapshot, ElementReference, RawAriaItem

RENDER_DEPTH = 2


@dataclass(frozen=True)
class RenderedView:
    components: list[RawAriaItem]
    references: frozenset[ElementReference]

    @cached_property
    def text(self) -> str:
        return yaml.safe_dump(
            self.components, sort_keys=False, allow_unicode=True, width=240
        )


class EllipsisAriaItem(AriaItem):
    """Render artifact AriaItem, produced when a node has
    too many children"""

    def __init__(self, ommited_items: int):
        super().__init__(f"[Omitted {ommited_items} intermediate items]")


@dataclass
class Renderer:
    max_depth: int = RENDER_DEPTH
    max_summary_labels: int = 4
    max_summary_label_chars: int = 80
    max_labels_per_level: int = 10

    actions: frozenset[type[Action]] = DEFAULT_ACTION_SET

    def render(self, aria_snapshot: AriaSnapshot) -> RenderedView:
        # collect visible reference in this set through the recursive _raw calls
        references: set[ElementReference] = set()
        components = [
            self._raw(item, aria_snapshot, references)
            for item in self._filter(aria_snapshot.items)
        ]
        return RenderedView(components, frozenset(references))

    def summarize(self, aria_item: AriaItem) -> str:
        labels = self.examples(aria_item)
        summary = f"{len(aria_item.children)} child nodes hidden"
        if labels:
            summary += f"; examples: {'; '.join(labels)}"
        return summary

    def examples(self, aria_item: AriaItem) -> list[str]:
        pending = deque(aria_item.children)
        labels: list[str] = []

        while pending and len(labels) < self.max_summary_labels:
            item = pending.popleft()
            pending.extend(item.children)

            if item.role in {"heading", "link", "button", "menuitem", "tab", "region"}:
                label = " ".join(item.name.split())[: self.max_summary_label_chars]
            elif item.role == "text" and item.value:
                label = " ".join(item.value.split())[: self.max_summary_label_chars]
            else:
                continue

            if label and label not in labels:
                labels.append(label)

        return labels

    def _filter(self, aria_items: list[AriaItem]) -> list[AriaItem]:
        return self._limit_items(
            [aria_item for aria_item in aria_items if aria_item.role != "separator"]
        )

    def _limit_items(self, aria_items: list[AriaItem]) -> list[AriaItem]:
        if len(aria_items) <= self.max_labels_per_level:
            return aria_items
        first_count = self.max_labels_per_level // 2
        last_count = self.max_labels_per_level - first_count
        return [
            *aria_items[:first_count],
            EllipsisAriaItem(len(aria_items) - self.max_labels_per_level),
            *(aria_items[-last_count:] if last_count else []),
        ]

    def _requires_reference(self, aria_item: AriaItem) -> bool:
        return any(
            issubclass(action, TransitiveAction) and action.is_target_item(aria_item)
            for action in self.actions
        )

    def _raw(
        self,
        aria_item: AriaItem,
        aria_snapshot: AriaSnapshot,
        references: set[ElementReference],
        depth: int = 0,
    ) -> RawAriaItem:
        if aria_item.is_flattenable:
            return self._raw(aria_item.children[0], aria_snapshot, references, depth)
        if (
            (reference := aria_snapshot.get_reference_for_item(aria_item)) is not None
        ) and self._requires_reference(aria_item):
            references.add(reference)
            name = f"{aria_item.name} [ref={reference}]"
        else:
            name = aria_item.name
        if aria_item.children:
            if depth < self.max_depth:
                return {
                    name: [
                        self._raw(child, aria_snapshot, references, depth + 1)
                        for child in self._filter(aria_item.children)
                    ]
                }
            else:
                return {name: self.summarize(aria_item)}
        if aria_item.value is not None:
            return {name: aria_item.value}
        return name
