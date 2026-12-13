"""Run Crawlstr on annotated database excerpts."""

import json
from concurrent.futures import ThreadPoolExecutor
from itertools import chain
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from crawlstr.agents.records import RecordDiscoveryAgent
from crawlstr.ai.chunking import sentence_boundaries
from crawlstr.browser import AgentBrowser
from crawlstr.config import AgentConfig
from crawlstr.records.evidence import extract_entity, extract_statements
from crawlstr.records.schema_discovery import discover_schema, metadata

ROOT = Path(__file__).resolve().parent
LANGS = ("en", "es")
# First alias is the fixed English prompt. Only scoring uses the alias mapping.
FIELDS = {
    "title": ("call title", "title", "título de la convocatoria", "título"),
    "deadline": ("application deadline", "deadline", "plazo", "fecha límite"),
    "budget": ("total budget", "budget", "presupuesto", "presupuesto total"),
    "applicants": (
        "eligible applicants",
        "beneficiaries",
        "beneficiarios",
        "solicitantes",
    ),
    "rate": (
        "funding rate",
        "aid intensity",
        "intensidad de ayuda",
        "porcentaje de ayuda",
    ),
}


def rows(name):
    lines = (ROOT / "data" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def result(task, row, gold, predicted, **info):
    return dict(
        task=task,
        id=row["id"],
        lang=row["lang"],
        source=row.get("source"),
        gold=gold,
        predicted=predicted,
        **info,
    )


def records(client):
    state = {
        "url": "https://grants.example/list",
        "record_definition": "An individual opportunity to apply for funding, such as a grant, fellowship or call for proposals.",
        "record_exclusions": [
            "Already funded projects",
            "Grant awards and funding results",
            "Directories and collections of opportunities",
            "Funding organisations",
            "News articles and funding announcements",
            "Application guidance",
        ],
    }
    # The single-record classifier never navigates. Only stub the browser.
    agent = RecordDiscoveryAgent(Mock(spec=AgentBrowser), client, max_steps=1)
    for row in rows("records"):
        state["url"] = row["source"]
        accepted = agent._accepts(state, row["text"])
        yield result(
            "records",
            row,
            ["accept"] if row["accept"] else [],
            ["accept"] if accepted else [],
        )


def retrieval(embedder):
    corpus = rows("retrieval")
    ids = [row["id"] for row in corpus]

    def unit(texts):
        vectors = np.asarray(embedder.embed(texts), dtype=float)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.all(np.isfinite(norms) & (norms > 0)):
            raise ValueError("Invalid embedding")
        return vectors / norms

    documents = unit([row["text"] for row in corpus])
    for lang in LANGS:
        queries = unit([row["queries"][lang] for row in corpus])
        for row, scores in zip(corpus, queries @ documents.T, strict=True):
            rank = [ids[i] for i in np.argsort(-scores, kind="stable")]
            yield {
                "task": "retrieval",
                "id": row["id"],
                "lang": lang,
                "source": row["source"],
                "target_lang": row["lang"],
                "rank": rank.index(row["id"]) + 1,
                "top3": rank[:3],
            }


def sources_for(row):
    origins = [
        {"kind": "html", "heading": "Eligibility"},
        {"kind": "html", "heading": "Details" if row["lang"] == "en" else "Detalles"},
        {
            "kind": "document",
            "title": "Annex" if row["lang"] == "en" else "Anexo",
            "document_id": 1,
            "url": "https://grants.example/1.pdf",
            "page_start": 1,
            "page_end": 1,
        },
    ]
    return [
        {"text": " ".join(sentences), "source": origins[i], "chunk_id": i or None}
        for i, sentences in enumerate(row["sources"])
    ]


def boundaries():
    for row in rows("evidence"):
        gold, predicted = [], []
        for i, sentences in enumerate(row["sources"]):
            text = " ".join(sentences)
            gold.extend(
                f"{i}:{len(' '.join(sentences[:j])) + 1}"
                for j in range(1, len(sentences))
            )
            predicted.extend(
                f"{i}:{offset}" for offset in sentence_boundaries(text)[1:-1]
            )
        yield result("boundaries", row, gold, predicted)


def evidence_scores(row, raw, final):
    # Alternatives express the same fact. Repeated representatives are false positives.
    sentences = list(chain.from_iterable(row["sources"]))
    canonical = {
        sentences[i]: sentences[group[0]] for group in row["facts"] for i in group
    }
    yield result("statements", row, list(canonical), raw, entity=row["entity"])
    for stage, spans in (("raw_facts", raw), ("evidence", final)):
        yield result(
            stage,
            row,
            list(dict.fromkeys(canonical.values())),
            [canonical.get(s, s) for s in spans],
            entity=row["entity"],
            representatives=spans,
        )


def evidence(client, embedder):
    with ThreadPoolExecutor(max_workers=8) as pool:
        for row in rows("evidence"):
            sources = sources_for(row)
            hits = extract_statements(sources, row["entity"], client, pool)
            groups = extract_entity(
                sources,
                row["entity"],
                client,
                min_found=AgentConfig.extraction_min_found,
                min_relevance=AgentConfig.extraction_min_relevance,
                context_limit=AgentConfig.extraction_context_limit,
            )
            yield from evidence_scores(
                row,
                [item["span"] for item in hits],
                [group["span"] for group in groups],
            )


def field_key(label):
    key = " ".join(label.casefold().replace("_", " ").split())
    return next((field for field, names in FIELDS.items() if key in names), key)


def gold_spans(row):
    if "gold_spans" in row:
        for field, start, end in row["gold_spans"]:
            if not 0 <= start < end <= len(row["text"]):
                raise ValueError(f"{row['id']}: invalid gold offsets")
            yield (field, start, end)
        return
    for field, values in row["gold"].items():
        for value in values:
            if row["text"].count(value) != 1:
                raise ValueError(f"{row['id']}: ambiguous or missing span {value}")
            start = row["text"].index(value)
            yield (field, start, start + len(value))


def extraction(extractor, discovery=None):
    task = "discovered" if discovery else "fixed"
    heldout = rows("metadata")
    development_rows = rows("discovery")
    for source in sorted({row["source"] for row in heldout}):
        cases = [row for row in heldout if row["source"] == source]
        records = {i: row["text"] for i, row in enumerate(cases)}
        if discovery:
            development = {
                i: row["text"]
                for i, row in enumerate(development_rows)
                if row["source"] == source
            }
            labels = discover_schema(
                development, discovery, extractor, extractor.config
            )
            yield result(
                "schema",
                {"id": source, "lang": cases[0]["lang"], "source": source},
                sorted({field for row in cases for field in row["gold"]}),
                [field_key(k) for k in labels],
                labels=labels,
            )
        else:
            labels = [names[0] for names in FIELDS.values()]
        extracted = metadata(records, extractor.extract(records, labels))
        for i, row in enumerate(cases):
            spans = [
                (field_key(label), hit["start"], hit["end"])
                for label, entries in extracted[i].items()
                for entry in entries or []
                for hit in entry["evidence"]
            ]
            yield result(task, row, sorted(gold_spans(row)), sorted(spans))
