"""Extract detail pages from crawled listing records."""

from .extract import (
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
    "detail_url",
    "extract_detail",
    "PostgresStore",
]
