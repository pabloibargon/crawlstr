"""Ingest, store, and enrich crawled records."""

from .pages import (
    DetailPage,
    DetailSection,
    DocumentReference,
    detail_url,
    extract_detail,
)
from .postgres import PostgresStore

__all__ = [
    "DetailPage",
    "DetailSection",
    "DocumentReference",
    "PostgresStore",
    "detail_url",
    "extract_detail",
]
