"""Extract detail pages from crawled listing records."""

from .extract import (
    DetailPage,
    DetailSection,
    DocumentReference,
    detail_url,
    extract_detail,
)

__all__ = [
    "DetailPage",
    "DetailSection",
    "DocumentReference",
    "detail_url",
    "extract_detail",
]
