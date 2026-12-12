"""Extract and filter source evidence for configured entities."""

import logging
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor

from ..ai.chunking import block_boundaries, sentence_boundaries
from ..config import AgentConfig


def extract_statements(
    sources, entity, client, pool, context_limit=AgentConfig.extraction_context_limit
):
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
        blocks = block_boundaries(text)
        expanded = {}
        for item in statements.values():
            span = item["span"]
            start = text.find(span)
            if start >= 0 and text.find(span, start + 1) < 0:
                left = blocks[bisect_right(blocks, start) - 1]
                right = blocks[bisect_left(blocks, start + len(span))]
                context = text[left:right].strip()
                if len(context) <= context_limit and span in context:
                    item["span"] = context
            span = item["span"]
            if span not in expanded or item["found"] > expanded[span]["found"]:
                expanded[span] = item
        return list(expanded.values())

    return [item for result in pool.map(extract, sources) for item in result]


def filter_groups(groups, entity, client, pool, min_relevance):
    criteria = {
        "relevant": f"The statement provides useful information regarding {entity}.",
        "irrelevant": f"The statement does not provide useful information regarding {entity}.",
    }

    def decide(group):
        state = {"statement": group["span"], "source": group["source"]}
        return client.probabilities(
            state, criteria, instructions=f"Information relevance regarding: {entity}"
        )

    results = []
    for group, p in zip(groups, pool.map(decide, groups)):
        if p["relevant"] >= min_relevance:
            group["relevance"] = p["relevant"]
            results.append(group)
    return results


def extract_entity(sources, entity, client, min_found, min_relevance, context_limit):
    with ThreadPoolExecutor(max_workers=8) as pool:
        logging.getLogger(__name__).info(
            "Extracting %s from %d sources", entity, len(sources)
        )
        items = extract_statements(sources, entity, client, pool, context_limit)
        logging.getLogger(__name__).info(
            "Extracted %d statements for %s", len(items), entity
        )
        unique = {}
        for item in items:
            if item["span"] in unique:
                group = unique[item["span"]]
                group["found"] = max(group["found"], item["found"])
                group["covered"].append(dict(item, coverage=1.0))
            else:
                unique[item["span"]] = dict(item, covered=[])
        groups = [group for group in unique.values() if group["found"] >= min_found]
        return filter_groups(groups, entity, client, pool, min_relevance)
