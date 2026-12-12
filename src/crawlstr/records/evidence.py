"""Extract, compress and filter source evidence for configured entities."""

import logging
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from ..ai.chunking import sentence_boundaries


def extract_statements(sources, entity, client, pool):
    def extract(source):
        text = source["text"]
        boundaries = sentence_boundaries(text)
        statements = {}
        for hit in client.extract(text, entity):
            start, end = hit["span"]
            if text[start:end] != hit["text"] or not 0 <= start < end <= len(text):
                raise RuntimeError("Invalid span returned by extraction model")
            left = max(b for b in boundaries if b <= start)
            right = min(b for b in boundaries if b >= end)
            while left < start and text[left].isspace():
                left += 1
            while right > end and text[right - 1].isspace():
                right -= 1
            key = (left, right)
            if key not in statements:
                statements[key] = {
                    "span": text[left:right],
                    "chunk_id": source["chunk_id"],
                    "source": source["source"],
                    "found": hit["found"],
                }
            else:
                statements[key]["found"] = max(statements[key]["found"], hit["found"])
        return list(statements.values())

    return [item for result in pool.map(extract, sources) for item in result]


def compress(items, entity, client, embedder, pool):
    if not items:
        return []
    vectors = np.asarray(embedder.embed([item["span"] for item in items]), dtype=float)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise ValueError("Cannot compare zero-length embedding vectors")
    unit = vectors / norms
    pairs = set()
    for start in range(0, len(items), 256):
        for i, scores in enumerate(unit[start : start + 256] @ unit.T, start):
            scores[i] = -np.inf
            for j in np.argsort(-scores, kind="stable")[:10]:
                if scores[j] >= 0.60:
                    pairs.add((min(i, int(j)), max(i, int(j))))
    pairs = sorted(
        (i, j)
        for i, j in pairs
        if not (
            items[i]["chunk_id"] == items[j]["chunk_id"]
            and items[i]["source"] == items[j]["source"]
            and (
                items[i]["chunk_id"] is not None
                or items[i]["source"]["kind"] == "summary"
            )
        )
    )
    criteria = {
        "keep_a": f"Statement A sufficiently covers the information in statement B regarding {entity}.",
        "keep_b": f"Statement B sufficiently covers the information in statement A regarding {entity}.",
        "keep_both": f"Both statements provide distinct and useful information regarding {entity}.",
    }

    def compare(pair):
        i, j = pair
        state = {
            "a": {"statement": items[i]["span"], "source": items[i]["source"]},
            "b": {"statement": items[j]["span"], "source": items[j]["source"]},
        }
        return client.probabilities(
            state, criteria, instructions=f"Information redundancy regarding: {entity}"
        )

    outgoing = {i: {} for i in range(len(items))}
    for (i, j), p in zip(pairs, pool.map(compare, pairs)):
        probability = p["keep_a"] + p["keep_b"]
        if probability >= 0.70:
            winner, loser = (i, j) if p["keep_a"] >= p["keep_b"] else (j, i)
            outgoing[winner][loser] = probability
    remaining = set(range(len(items)))
    groups = []
    while remaining:

        def rank(i):
            children = remaining.intersection(outgoing[i])
            return (
                len(children),
                sum(outgoing[i][j] for j in children),
                items[i]["found"],
                len(items[i]["span"]),
                -i,
            )

        i = max(remaining, key=rank)
        children = sorted(remaining.intersection(outgoing[i]))
        groups.append(
            (
                i,
                {
                    **items[i],
                    "covered": [
                        dict(items[j], coverage=outgoing[i][j]) for j in children
                    ],
                },
            )
        )
        remaining.difference_update([i, *children])
    return [group for _, group in sorted(groups)]


def filter_groups(groups, entity, client, pool):
    criteria = {
        "relevant": f"The statement provides useful information regarding {entity}.",
        "irrelevant": f"The statement does not provide useful information regarding {entity}.",
    }

    def decide(group):
        state = {"statement": group["span"], "source": group["source"]}
        if group["covered"]:
            state["covered_statements"] = [
                {"statement": c["span"], "source": c["source"]}
                for c in group["covered"]
            ]
        return client.probabilities(
            state, criteria, instructions=f"Information relevance regarding: {entity}"
        )

    results = []
    for group, p in zip(groups, pool.map(decide, groups)):
        if p["irrelevant"] < 0.70:
            group["relevance"] = p["relevant"]
            results.append(group)
    return results


def extract_entity(sources, entity, client, embedder):
    with ThreadPoolExecutor(max_workers=8) as pool:
        logging.getLogger(__name__).info(
            "Extracting %s from %d sources", entity, len(sources)
        )
        items = extract_statements(sources, entity, client, pool)
        logging.getLogger(__name__).info(
            "Extracted %d statements for %s", len(items), entity
        )
        groups = compress(items, entity, client, embedder, pool)
        logging.getLogger(__name__).info(
            "Compressed %s into %d groups", entity, len(groups)
        )
        return filter_groups(groups, entity, client, pool)
