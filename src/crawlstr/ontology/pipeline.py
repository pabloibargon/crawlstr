"""Discover metadata schemas and populate stored record summaries."""

import logging
import os
from collections import defaultdict

import httpx
from psycopg.types.json import Jsonb

from ..config import Config
from ..detail.postgres import PostgresStore
from .schema_discovery import (
    FieldDiscovery,
    MetadataExtractor,
    Settings,
    discover_schema,
    metadata,
)

logger = logging.getLogger(__name__)


def populate_metadata(store: PostgresStore, config: Config) -> None:
    """Discover source schemas and populate metadata after crawling."""
    settings = Settings()
    gliner_model = "fastino/gliner2.5-multi-v1"
    lfm_model = "lfm3"
    rows = store.connection.execute(
        "SELECT id, source_url, summary FROM records WHERE source_url = %s AND btrim(summary) <> '' ORDER BY id",
        (config.agent.start_url,),
    ).fetchall()
    sources: dict[str, dict[int, str]] = defaultdict(dict)
    for record_id, source, summary in rows:
        sources[source][record_id] = summary
    if not sources:
        logger.info("No summaries to process")
        return
    from gliner2 import AutoExtractor

    model = AutoExtractor.from_pretrained(gliner_model, map_location="cpu")
    extractor = MetadataExtractor(model, settings)
    with httpx.Client(
        base_url=os.getenv("OLLAMA_HOST", config.embedding.base_url), timeout=600
    ) as client:
        discovery = FieldDiscovery(client, lfm_model, settings.seed)
        for source, records in sources.items():
            labels = discover_schema(records, discovery, extractor, settings)
            if not labels:
                logger.warning("No usable fields discovered for %s", source)
                continue
            values = metadata(records, extractor.extract(records, labels))
            with (
                store.connection.transaction(),
                store.connection.cursor() as cursor,
            ):
                for record_id, fields in values.items():
                    cursor.execute(
                        "UPDATE records SET metadata = %s WHERE id = %s AND source_url = %s AND summary = %s",
                        (Jsonb(fields), record_id, source, records[record_id]),
                    )
                    if cursor.rowcount != 1:
                        raise RuntimeError(
                            f"Record {record_id} changed during metadata extraction"
                        )
            logger.info(
                "Populated metadata for %s records from %s", len(records), source
            )
