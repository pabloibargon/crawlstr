"""Discover source-specific summary fields and extract their evidence."""

import json
import random
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class Settings:
    discovery_records: int = 10
    development_records: int = 20
    seed: int = 42
    min_discovery: float = 0.20
    min_support: float = 0.75
    max_constancy: float = 0.85
    max_redundancy: float = 0.65
    span_iou: float = 0.80
    threshold: float = 0.50
    label_batch_size: int = 0

    def __post_init__(self) -> None:
        if not 1 <= self.discovery_records <= self.development_records:
            raise ValueError("Discovery count must be between 1 and development count")
        if self.label_batch_size < 0 or not 0 <= self.threshold <= 1:
            raise ValueError("Invalid extraction settings")
        if not all(
            0 < x <= 1
            for x in (
                self.min_discovery,
                self.min_support,
                self.max_constancy,
                self.max_redundancy,
                self.span_iou,
            )
        ):
            raise ValueError("Invalid discovery thresholds")


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _key(value: str) -> str:
    return _normalize(value.replace("_", " "))


_SCHEMA = {
    "type": "object",
    "properties": {
        "fields": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"key": {"type": "string"}, "value": {"type": "string"}},
                "required": ["key", "value"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["fields"],
    "additionalProperties": False,
}


class FieldDiscovery:
    def __init__(self, client: httpx.Client, model: str, seed: int = 42):
        self.client, self.model, self.seed = client, model, seed

    def discover(self, text: str) -> list[str]:
        response = self.client.post(
            "api/chat",
            json={
                "model": self.model,
                "stream": False,
                "think": False,
                "format": _SCHEMA,
                "options": {
                    "temperature": 0.1,
                    "top_k": 50,
                    "repeat_penalty": 1.1,
                    "num_ctx": 8192,
                    "num_predict": 4096,
                    "seed": self.seed,
                },
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "Extract structured information from this text.\n"
                            "Discover the field names yourself.\n"
                            "Only extract information supported by the text.\n"
                            "Ignore interface elements and navigation labels.\n"
                            'Return only JSON in the following format:\n{"fields": [{"key": "...", "value": "..."}]}\n\nText:\n'
                            + text
                        ),
                    }
                ],
            },
        )
        response.raise_for_status()
        result = response.json()
        if result.get("done_reason") == "length":
            raise ValueError("Discovery response was truncated")
        obj = json.loads(result["message"]["content"])
        if (
            not isinstance(obj, dict)
            or set(obj) != {"fields"}
            or not isinstance(obj["fields"], list)
        ):
            raise ValueError("Invalid discovery response")
        labels = []
        for item in obj["fields"]:
            if (
                not isinstance(item, dict)
                or set(item) != {"key", "value"}
                or not all(isinstance(v, str) for v in item.values())
            ):
                raise ValueError("Invalid discovery field")
            if _key(item["key"]):
                labels.append(item["key"].strip())
        return list(dict.fromkeys(labels))


# Hits contain record IDs and offsets into the original summaries.
Hits = dict[str, set[tuple[int, int, int]]]


class MetadataExtractor:
    def __init__(self, model: Any, settings: Settings):
        self.model, self.settings = model, settings

    def extract(self, records: dict[int, str], labels: list[str]) -> Hits:
        hits: Hits = {_key(label): set() for label in labels}
        labels = list(dict.fromkeys(labels))
        size = self.settings.label_batch_size or max(1, len(labels))
        for record_id, text in records.items():
            for start in range(0, len(labels), size):
                batch = labels[start : start + size]
                result = self.model.extract_entities(
                    text,
                    batch,
                    threshold=self.settings.threshold,
                    include_confidence=True,
                    include_spans=True,
                )
                for label, spans in result["entities"].items():
                    if label not in batch:
                        raise ValueError(f"Unexpected extraction label: {label!r}")
                    for span in spans:
                        a, b, value = span["start"], span["end"], span["text"]
                        if not (0 <= a < b <= len(text)) or text[a:b] != value:
                            raise ValueError(
                                f"Invalid extraction offsets for record {record_id}"
                            )
                        if _normalize(value):
                            hits[_key(label)].add((record_id, a, b))
        return hits


def _overlap(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    if a[0] != b[0]:
        return 0.0
    return max(0, min(a[2], b[2]) - max(a[1], b[1])) / (
        max(a[2], b[2]) - min(a[1], b[1])
    )


def _metrics(
    hits: Hits,
    records: dict[int, str],
    discovery: dict[str, set[int]],
    count: int,
    settings: Settings,
) -> dict[str, tuple[float, float, float, float, float]]:
    result = {}
    for key, spans in hits.items():
        values: dict[int, set[str]] = defaultdict(set)
        for rid, start, end in spans:
            values[rid].add(_normalize(records[rid][start:end]))
        counts = Counter(value for group in values.values() for value in group)
        d = len(discovery[key]) / count
        e = len(values) / len(records) if records else 0.0
        c = max(counts.values(), default=0) / len(values) if values else 0.0
        redundant = sum(
            any(
                other != key and _overlap(span, candidate) >= settings.span_iou
                for other, candidates in hits.items()
                for candidate in candidates
            )
            for span in spans
        )
        r = redundant / len(spans) if spans else 0.0
        result[key] = (d, e, c, r, d * e * (1 - c) * (1 - r))
    return result


def _prune(
    hits: Hits,
    records: dict[int, str],
    discovery: dict[str, set[int]],
    count: int,
    settings: Settings,
) -> Hits:
    active = dict(hits)
    for key, (d, e, c, _, _) in _metrics(
        active, records, discovery, count, settings
    ).items():
        if (
            d < settings.min_discovery
            or e < settings.min_support
            or c >= settings.max_constancy
        ):
            del active[key]
    while active:
        stats = _metrics(active, records, discovery, count, settings)
        redundant = [
            key for key, values in stats.items() if values[3] >= settings.max_redundancy
        ]
        if not redundant:
            break
        key = min(redundant, key=lambda k: (stats[k][4], stats[k][0] * stats[k][1], k))
        del active[key]
    return active


def discover_schema(
    records: dict[int, str],
    discovery: FieldDiscovery,
    extractor: MetadataExtractor,
    settings: Settings,
) -> list[str]:
    """Cross-apply discovered schemas, then validate and prune once more."""
    if not records:
        return []
    ids = random.Random(settings.seed).sample(
        list(records), min(settings.development_records, len(records))
    )
    development = {rid: records[rid] for rid in ids}
    discovery_ids = ids[: settings.discovery_records]
    support: dict[str, set[int]] = defaultdict(set)
    schemas: dict[tuple[str, ...], None] = {}
    for rid in discovery_ids:
        labels = discovery.discover(records[rid])
        for label in labels:
            support[_key(label)].add(rid)
        if labels:
            schemas[tuple(labels)] = None
    hits: Hits = {key: set() for key in support}
    for labels in schemas:
        for key, spans in extractor.extract(development, list(labels)).items():
            hits[key].update(spans)
    hits = dict(
        sorted(
            hits.items(),
            key=lambda item: (
                -len(support[item[0]]),
                -len({s[0] for s in item[1]}),
                item[0],
            ),
        )
    )
    candidates = _prune(hits, development, support, len(discovery_ids), settings)
    validated = extractor.extract(development, list(candidates))
    return list(_prune(validated, development, support, len(discovery_ids), settings))


def metadata(records: dict[int, str], hits: Hits) -> dict[int, dict[str, Any]]:
    """Build multi-valued fields with offsets into each record's summary."""
    result: dict[int, dict[str, Any]] = {
        rid: {key: None for key in hits} for rid in records
    }
    groups: dict[tuple[int, str], dict[str, Any]] = defaultdict(dict)
    for key, spans in hits.items():
        for rid, start, end in sorted(spans):
            value = records[rid][start:end]
            entry = groups[rid, key].setdefault(
                _normalize(value), {"value": value, "evidence": []}
            )
            entry["evidence"].append(
                {"kind": "summary", "start": start, "end": end, "text": value}
            )
    for (rid, key), values in groups.items():
        result[rid][key] = list(values.values())
    return result
