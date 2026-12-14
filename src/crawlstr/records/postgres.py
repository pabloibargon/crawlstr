"""Persist and read crawl records and their RAG content in PostgreSQL."""

import json
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, LiteralString, cast

import psycopg
from psycopg import sql
from psycopg.rows import dict_row


@dataclass(frozen=True)
class EmbeddedChunk:
    text: str
    embedding: list[float]
    page_start: int | None = None
    page_end: int | None = None


@dataclass(frozen=True)
class EmbeddedSection:
    heading: str | None
    level: int | None
    anchor: str | None
    chunks: list[EmbeddedChunk]
    document_digests: list[str]


@dataclass(frozen=True)
class EmbeddedDocument:
    digest: str
    url: str
    format: str
    chunks: list[EmbeddedChunk]
    title: str | None = None


class PostgresStore:
    def __init__(self, connection: psycopg.Connection):
        self.connection = connection

    @classmethod
    @contextmanager
    def open(cls, dsn: str, dimensions: int) -> Generator["PostgresStore", None, None]:
        with psycopg.connect(dsn, autocommit=True) as connection:
            store = cls(connection)
            store.initialize_schema(dimensions)
            yield store

    def initialize_schema(self, dimensions: int) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with self.connection.transaction():
            # The SQL template is shipped with this module.
            self.connection.execute(
                sql.SQL(cast(LiteralString, schema)).format(
                    dimensions=sql.Literal(dimensions)
                )
            )

    def has_document(self, digest: str) -> bool:
        row = self.connection.execute(
            "SELECT id FROM documents WHERE digest = %s", (digest,)
        ).fetchone()
        return row is not None

    def write_record(
        self,
        source_url: str,
        detail_page_url: str | None,
        summary: str,
        summary_embedding: list[float],
        sections: list[EmbeddedSection] | None,
        documents: list[EmbeddedDocument],
    ) -> int:
        """Upsert a record and atomically replace its successfully retrieved detail."""
        conflict = (
            sql.SQL("(source_url, md5(summary)) WHERE detail_page_url IS NULL")
            if detail_page_url is None
            else sql.SQL(
                "(source_url, detail_page_url) WHERE detail_page_url IS NOT NULL"
            )
        )
        with self.connection.transaction(), self.connection.cursor() as cursor:
            (record_id,) = cursor.execute(
                sql.SQL("""
                    INSERT INTO records (source_url, detail_page_url, summary, summary_embedding)
                    VALUES (%s, %s, %s, %s::vector)
                    ON CONFLICT {} DO UPDATE SET
                        metadata = NULL,
                        summary = EXCLUDED.summary, summary_embedding = EXCLUDED.summary_embedding
                    RETURNING id
                """).format(conflict),
                (
                    source_url,
                    detail_page_url,
                    summary,
                    json.dumps(summary_embedding),
                ),
            ).fetchall()[0]
            if sections is not None:
                document_ids = {
                    document.digest: self._write_document(cursor, document)
                    for document in sorted(
                        documents, key=lambda document: document.digest
                    )
                }
                self._replace_sections(cursor, record_id, sections, document_ids)
        return record_id

    def _write_document(
        self, cursor: psycopg.Cursor, document: EmbeddedDocument
    ) -> int:
        inserted = cursor.execute(
            """
            INSERT INTO documents (digest, url, format, title) VALUES (%s, %s, %s, %s)
            ON CONFLICT (digest) DO NOTHING RETURNING id
            """,
            (document.digest, document.url, document.format, document.title),
        ).fetchone()
        if inserted is None:
            (document_id,) = cursor.execute(
                "UPDATE documents SET title = COALESCE(title, %s) WHERE digest = %s RETURNING id",
                (document.title, document.digest),
            ).fetchall()[0]
            return document_id

        (document_id,) = inserted
        for ordinal, chunk in enumerate(document.chunks):
            chunk_id = self._insert_chunk(cursor, chunk)
            cursor.execute(
                """
                INSERT INTO document_chunk (document_id, chunk_id, page_start, page_end, ordinal)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (document_id, chunk_id, chunk.page_start, chunk.page_end, ordinal),
            )
        return document_id

    def _replace_sections(
        self,
        cursor: psycopg.Cursor,
        record_id: int,
        sections: list[EmbeddedSection],
        document_ids: dict[str, int],
    ) -> None:
        old_chunks = cursor.execute(
            """
            SELECT sc.chunk_id FROM section_chunk sc
            JOIN detail_sections s ON s.id = sc.section_id WHERE s.record_id = %s
            """,
            (record_id,),
        ).fetchall()
        cursor.execute("DELETE FROM detail_sections WHERE record_id = %s", (record_id,))
        cursor.execute(
            """
            DELETE FROM content_chunk c WHERE c.id = ANY(%s)
            AND NOT EXISTS (SELECT 1 FROM section_chunk WHERE chunk_id = c.id)
            AND NOT EXISTS (SELECT 1 FROM document_chunk WHERE chunk_id = c.id)
            """,
            ([chunk_id for (chunk_id,) in old_chunks],),
        )

        parents: list[tuple[int, int]] = []
        for ordinal, section in enumerate(sections):
            if section.level is not None:
                while parents and parents[-1][0] >= section.level:
                    parents.pop()
            parent_id = parents[-1][1] if parents else None
            (section_id,) = cursor.execute(
                """
                INSERT INTO detail_sections (record_id, heading, level, anchor, parent_id, ordinal)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
                """,
                (
                    record_id,
                    section.heading,
                    section.level,
                    section.anchor,
                    parent_id,
                    ordinal,
                ),
            ).fetchall()[0]
            if section.level is not None:
                parents.append((section.level, section_id))
            for position, chunk in enumerate(section.chunks):
                chunk_id = self._insert_chunk(cursor, chunk)
                cursor.execute(
                    "INSERT INTO section_chunk (section_id, chunk_id, ordinal) VALUES (%s, %s, %s)",
                    (section_id, chunk_id, position),
                )
            cursor.executemany(
                "INSERT INTO section_document (section_id, document_id) VALUES (%s, %s)",
                [
                    (section_id, document_ids[digest])
                    for digest in section.document_digests
                ],
            )

    def _insert_chunk(self, cursor: psycopg.Cursor, chunk: EmbeddedChunk) -> int:
        (chunk_id,) = cursor.execute(
            "INSERT INTO content_chunk (text, embedding) VALUES (%s, %s::vector) RETURNING id",
            (chunk.text, json.dumps(chunk.embedding)),
        ).fetchall()[0]
        return chunk_id

    def get_record(self, record_id: int) -> dict[str, Any]:
        """Read one existing record with its sections, document links and chunks."""
        with self.connection.cursor(row_factory=dict_row) as cursor:
            record = cursor.execute(
                """
                SELECT r.id, r.source_url, r.detail_page_url, r.summary, r.metadata,
                       COALESCE((SELECT jsonb_agg(
                           to_jsonb(s) || jsonb_build_object(
                               'chunks', COALESCE((SELECT jsonb_agg(
                                   jsonb_build_object('id', c.id, 'text', c.text, 'ordinal', sc.ordinal)
                                   ORDER BY sc.ordinal)
                                   FROM section_chunk sc JOIN content_chunk c ON c.id = sc.chunk_id
                                   WHERE sc.section_id = s.id), '[]'::jsonb),
                               'documents', COALESCE((SELECT jsonb_agg(
                                   to_jsonb(d) || jsonb_build_object('chunks', COALESCE((
                                       SELECT jsonb_agg(jsonb_build_object(
                                           'id', c.id, 'text', c.text, 'ordinal', dc.ordinal,
                                           'page_start', dc.page_start, 'page_end', dc.page_end
                                       ) ORDER BY dc.ordinal)
                                       FROM document_chunk dc JOIN content_chunk c ON c.id = dc.chunk_id
                                       WHERE dc.document_id = d.id
                                   ), '[]'::jsonb)) ORDER BY d.id)
                                   FROM section_document sd JOIN documents d ON d.id = sd.document_id
                                   WHERE sd.section_id = s.id), '[]'::jsonb)
                           ) ORDER BY s.ordinal)
                           FROM detail_sections s WHERE s.record_id = r.id), '[]'::jsonb) AS sections
                FROM records r WHERE r.id = %s
                """,
                (record_id,),
            ).fetchone()
            if record is None:
                raise LookupError(f"Record {record_id} not found")
            return record

    def search_summaries(
        self, embedding: list[float], limit: int = 10
    ) -> list[dict[str, Any]]:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT id, source_url, detail_page_url, summary,
                       summary_embedding <=> %s::vector AS distance
                FROM records ORDER BY distance, id LIMIT %s
                """,
                (json.dumps(embedding), limit),
            ).fetchall()
