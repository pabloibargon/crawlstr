"""Turn an emitted crawl row into a stored record and its content."""

import json
import logging
import re
from collections.abc import Iterator
from hashlib import sha256
from zipfile import BadZipFile

from docx.opc.exceptions import PackageNotFoundError
from pypdf.errors import PyPdfError

from ..ai.chunking import Chunker
from ..ai.embedding import EmbeddingModel
from ..browser.aria import AriaItem
from ..browser.session import AgentBrowser
from .documents import extract_document
from .pages import DetailSection, DocumentReference, detail_url, extract_detail
from .postgres import EmbeddedChunk, EmbeddedDocument, EmbeddedSection, PostgresStore

logger = logging.getLogger(__name__)
_ARIA_STATE = re.compile(r"(?:\s+\[[^\[\]]+\])+$")


def _summary_text(items: list[AriaItem]) -> Iterator[str]:
    for item in items:
        if item.name.startswith("/"):
            continue
        _, _, label = item.name.partition(" ")
        if label.startswith('"'):
            try:
                label, _ = json.JSONDecoder().raw_decode(label)
            except json.JSONDecodeError:
                label = _ARIA_STATE.sub("", label).strip('"')
        else:
            label = _ARIA_STATE.sub("", " " + label).strip()
        for value in (label, item.value):
            if value and (text := " ".join(str(value).split())):
                yield text
        yield from _summary_text(item.children)


class RecordIngestion:
    def __init__(self, store: PostgresStore, chunker: Chunker, model: EmbeddingModel):
        self.store = store
        self.chunker = chunker
        self.model = model

    def __call__(self, browser: AgentBrowser, row: list[AriaItem]) -> None:
        summary = "\n".join(dict.fromkeys(_summary_text(row)))
        url = detail_url(row, browser.page.url)
        logger.info("Processing record: %s", url or summary[:150])
        detail = extract_detail(row, browser=browser) if url else None
        sections = None
        documents: dict[str, EmbeddedDocument] = {}
        document_links: dict[int, list[str]] = {}
        text_chunks: list[list[str]] = []

        if detail is not None:
            sections = detail.sections
            for reference in detail.documents:
                document = self._ingest_document(browser, reference, documents)
                if document is None:
                    continue
                documents[document.digest] = document
                for ordinal in reference.section_ordinals or (0,):
                    digests = document_links.setdefault(ordinal, [])
                    if document.digest not in digests:
                        digests.append(document.digest)
            if documents and not sections:
                sections = [DetailSection(detail.title, None, None, "")]
            text_chunks = [
                list(self.chunker.split(section.text)) for section in sections
            ]

        texts = [summary, *(text for group in text_chunks for text in group)]
        embeddings = iter(self.model.embed(texts))
        summary_embedding = next(embeddings)
        embedded_sections = None
        if sections is not None:
            embedded_sections = [
                EmbeddedSection(
                    section.heading,
                    section.level,
                    section.anchor,
                    [EmbeddedChunk(text, next(embeddings)) for text in group],
                    document_links.get(ordinal, []),
                )
                for ordinal, (section, group) in enumerate(
                    zip(sections, text_chunks, strict=True)
                )
            ]
        record_id = self.store.write_record(
            browser.config.agent.start_url,
            url,
            summary,
            summary_embedding,
            embedded_sections,
            list(documents.values()),
        )
        logger.info("Stored record %s in PostgreSQL", record_id)

    def _ingest_document(
        self,
        browser: AgentBrowser,
        reference: DocumentReference,
        documents: dict[str, EmbeddedDocument],
    ) -> EmbeddedDocument | None:
        logger.info("Processing document: %s", reference.url)
        data = browser.fetch_document(reference.url)
        if data is None:
            return None
        digest = sha256(data).hexdigest()
        if digest in documents:
            return documents[digest]
        chunks = []
        if not self.store.has_document(digest):
            try:
                parts = [
                    (chunk, part.page)
                    for part in extract_document(data, reference.format)
                    for chunk in self.chunker.split(part.text)
                ]
            except (
                BadZipFile,
                PackageNotFoundError,
                PyPdfError,
                KeyError,
                OSError,
                SyntaxError,
                ValueError,
            ) as exc:
                logger.warning("Could not extract document %s: %s", reference.url, exc)
                return None
            if not parts:
                logger.warning("Document has no extractable text: %s", reference.url)
            logger.info("Document %s has %d chunks", reference.url, len(parts))
            vectors = self.model.embed([text for text, _ in parts])
            chunks = [
                EmbeddedChunk(text, vector, page)
                for (text, page), vector in zip(parts, vectors, strict=True)
            ]
        return EmbeddedDocument(
            digest, reference.url, reference.format, chunks, reference.label or None
        )
