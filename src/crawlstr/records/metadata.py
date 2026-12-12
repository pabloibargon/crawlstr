"""Discover metadata schemas and populate stored record summaries."""

import json
import logging
import os
from collections import defaultdict
from contextlib import nullcontext
from dataclasses import replace

from psycopg.types.json import Jsonb

from ..ai.decision import DecisionClient
from ..ai.embedding import EmbeddingModel
from ..ai.generation import GenerationClient
from ..config import Config
from .evidence import extract_entity
from .postgres import PostgresStore
from .schema_discovery import (
    FieldDiscovery,
    MetadataExtractor,
    discover_schema,
    metadata,
)

logger = logging.getLogger(__name__)


def select_sources(record, store, vector, config):
    def rank(sources, limit):
        if not sources or not limit:
            return []
        rows = store.connection.execute(
            "SELECT id FROM content_chunk WHERE id = ANY(%s) "
            "ORDER BY embedding <=> %s::vector, id LIMIT %s",
            (list(sources), json.dumps(vector, allow_nan=False), limit),
        ).fetchall()
        return [sources[chunk_id] for (chunk_id,) in rows]

    html, sections = {}, {}
    for section in record["sections"]:
        for chunk in section["chunks"]:
            chunk_id = chunk["id"]
            sections[chunk_id] = section
            html[chunk_id] = {
                "text": chunk["text"],
                "chunk_id": chunk_id,
                "source": {"kind": "html", "heading": section["heading"]},
            }
    selected = rank(html, config.agent.extraction_html_limit)
    documents = {
        doc["id"]: doc
        for source in selected
        for doc in sections[source["chunk_id"]]["documents"]
    }
    chunks = {
        c["id"]: {
            "text": c["text"],
            "chunk_id": c["id"],
            "source": {
                "kind": "document",
                "document_id": doc["id"],
                "url": doc["url"],
                "title": doc["title"],
                "page_start": c["page_start"],
                "page_end": c["page_end"],
            },
        }
        for doc in documents.values()
        for c in doc["chunks"]
    }
    return selected + rank(chunks, config.agent.extraction_document_limit)


def populate_metadata(
    store: PostgresStore, config: Config, embedder: EmbeddingModel
) -> None:
    """Discover source schemas and populate metadata after crawling."""
    rows = store.connection.execute(
        "SELECT id, source_url, summary FROM records WHERE source_url = %s ORDER BY id",
        (config.agent.start_url,),
    ).fetchall()
    summaries: dict[str, dict[int, str]] = defaultdict(dict)
    for record_id, source, summary in rows:
        if summary.strip():
            summaries[source][record_id] = summary
    if not rows:
        logger.info("No records to process")
        return
    logger.info("Discovering metadata for %d records", len(rows))
    values = {}
    if summaries:
        from gliner2 import AutoExtractor

        model = AutoExtractor.from_pretrained(
            config.discovery.model, map_location="cpu"
        )
        extractor = MetadataExtractor(model, config.discovery)
        generation = config.generation
        if host := os.getenv("OLLAMA_HOST"):
            generation = replace(generation, base_url=host)
        with GenerationClient.open(generation) as client:
            discovery = FieldDiscovery(client, config.discovery.seed)
            for source, records in summaries.items():
                labels = discover_schema(
                    records, discovery, extractor, config.discovery
                )
                if not labels:
                    logger.warning("No usable fields discovered for %s", source)
                    continue
                values.update(metadata(records, extractor.extract(records, labels)))

    decision_client = (
        DecisionClient.open(config.model)
        if config.agent.extraction
        else nullcontext(None)
    )
    with decision_client as client:
        for record_id, _, summary in rows:
            if record_id not in values and not config.agent.extraction:
                continue
            logger.info("Extracting metadata for record %s", record_id)
            record = store.get_record(record_id)
            fields = values.get(record_id, {}) | {
                entity: extract_entity(
                    select_sources(record, store, embedder.embed([entity])[0], config),
                    entity,
                    client,
                    min_found=config.agent.extraction_min_found,
                    min_relevance=config.agent.extraction_min_relevance,
                    context_limit=config.agent.extraction_context_limit,
                )
                for entity in config.agent.extraction
            }
            with store.connection.transaction():
                store.connection.execute(
                    "SELECT id FROM records WHERE id = %s FOR UPDATE", (record_id,)
                )
                current = store.get_record(record_id)
                if current["summary"] != summary or (
                    current["summary"],
                    current["sections"],
                ) != (
                    record["summary"],
                    record["sections"],
                ):
                    raise RuntimeError(f"Record {record_id} changed during extraction")
                store.connection.execute(
                    "UPDATE records SET metadata = %s WHERE id = %s",
                    (Jsonb(fields), record_id),
                )
            logger.info("Stored metadata for record %s", record_id)
