"""The application schema and all records live inside a rolled-back test schema."""

import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from crawlstr.config import PostgresConfig
from crawlstr.records.postgres import (
    EmbeddedChunk,
    EmbeddedDocument,
    EmbeddedSection,
    PostgresStore,
)


@pytest.fixture
def store():
    dsn = os.getenv("CRAWLSTR_TEST_DSN", PostgresConfig.dsn)
    try:
        db = psycopg.connect(dsn, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")
    with db, db.transaction(force_rollback=True):
        if (
            db.execute("SELECT 1 WHERE to_regtype('vector') IS NOT NULL").fetchone()
            is None
        ):
            pytest.skip("pgvector unavailable in test database")
        namespace = sql.Identifier("crawlstr_test_" + uuid4().hex)
        try:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(namespace))
        except psycopg.errors.InsufficientPrivilege:
            pytest.skip("The test role cannot create an isolated schema")
        db.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(namespace))
        store = PostgresStore(db)
        store.initialize_schema(dimensions=3)
        assert db.execute(
            "SELECT relnamespace = current_schema()::regnamespace FROM pg_class WHERE oid = 'records'::regclass"
        ).fetchone() == (True,)
        yield store


@pytest.fixture
def record():
    document = EmbeddedDocument(
        "rules-2027",
        "https://portal.example/rules.pdf",
        "pdf",
        [EmbeddedChunk("Applicants must be SMEs.", [0, 1, 0], 4, 5)],
        "Rules",
    )
    return {
        "source_url": "https://portal.example/list",
        "detail_page_url": "https://portal.example/grant",
        "summary": "Innovació industrial 2027",
        "summary_embedding": [1, 0, 0],
        "sections": [
            EmbeddedSection("Ajuts", 1, "ajuts", [], []),
            EmbeddedSection(
                "Requisits",
                2,
                "requisits",
                [EmbeddedChunk("Establiment a Catalunya.", [0, 1, 0])],
                [document.digest],
            ),
            EmbeddedSection(
                "Imports", 2, "imports", [EmbeddedChunk("30.000 €", [0, 0, 1])], []
            ),
        ],
        "documents": [document],
    }


def test_reingestion_preserves_unavailable_detail_and_replaces_successful_detail(
    store, record
):
    rid = store.write_record(**record)
    sections = store.get_record(rid)["sections"]
    root, requirements, amounts = sections
    assert requirements["parent_id"] == amounts["parent_id"] == root["id"]
    annex = requirements["documents"][0]["chunks"][0]
    assert (annex["page_start"], annex["page_end"]) == (4, 5)
    store.connection.execute("UPDATE records SET metadata = '{}' WHERE id = %s", (rid,))
    updated = dict(record, summary="Revised call", sections=None, documents=[])
    assert store.write_record(**updated) == rid
    saved = store.get_record(rid)
    assert saved["summary"] == "Revised call" and saved["metadata"] is None
    assert saved["sections"] == sections
    assert store.write_record(**dict(updated, sections=[])) == rid
    assert store.get_record(rid)["sections"] == []
    assert store.connection.execute("SELECT id FROM content_chunk").fetchall() == [
        (annex["id"],)
    ]


def test_bad_chunk_rolls_back_the_whole_revision(store, record):
    rid = store.write_record(**record)
    before = store.get_record(rid)
    malformed = EmbeddedSection(
        "New", 1, None, [EmbeddedChunk("bad dimension", [1, 0])], []
    )
    with pytest.raises(psycopg.DataError):
        store.write_record(
            **dict(record, summary="Broken revision", sections=[malformed])
        )
    assert store.get_record(rid) == before


def test_missing_detail_url_falls_back_to_summary_within_source(store, record):
    first = dict(record, detail_page_url=None)
    rid = store.write_record(**first)
    assert store.write_record(**first) == rid
    other = dict(
        first, source_url="https://portal.example/second", summary_embedding=[0, 1, 0]
    )
    second = store.write_record(**other)
    assert rid != second
    assert [r["id"] for r in store.search_summaries([0, 1, 0])] == [second, rid]
    assert store.connection.execute("SELECT count(*) FROM documents").fetchone() == (1,)
    assert store.connection.execute(
        "SELECT count(*) FROM document_chunk"
    ).fetchone() == (1,)
