CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS records (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_url text NOT NULL,
    detail_page_url text,
    summary text NOT NULL,
    summary_embedding vector({dimensions}) NOT NULL,
    metadata jsonb
);

ALTER TABLE records ADD COLUMN IF NOT EXISTS metadata jsonb;

CREATE UNIQUE INDEX IF NOT EXISTS records_detail_key
    ON records (source_url, detail_page_url) WHERE detail_page_url IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS records_summary_key
    ON records (source_url, md5(summary)) WHERE detail_page_url IS NULL;

CREATE TABLE IF NOT EXISTS detail_sections (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    record_id bigint NOT NULL REFERENCES records(id) ON DELETE CASCADE,
    heading text,
    level smallint,
    anchor text,
    parent_id bigint REFERENCES detail_sections(id) ON DELETE CASCADE,
    ordinal integer NOT NULL,
    UNIQUE (record_id, ordinal)
);

CREATE TABLE IF NOT EXISTS documents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    digest text NOT NULL UNIQUE,
    url text NOT NULL,
    title text,
    format text NOT NULL CHECK (format IN ('pdf', 'docx'))
);

ALTER TABLE documents ADD COLUMN IF NOT EXISTS title text;

CREATE TABLE IF NOT EXISTS section_document (
    section_id bigint NOT NULL REFERENCES detail_sections(id) ON DELETE CASCADE,
    document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    PRIMARY KEY (section_id, document_id)
);

CREATE TABLE IF NOT EXISTS content_chunk (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    text text NOT NULL,
    embedding vector({dimensions}) NOT NULL
);

CREATE TABLE IF NOT EXISTS section_chunk (
    section_id bigint NOT NULL REFERENCES detail_sections(id) ON DELETE CASCADE,
    chunk_id bigint NOT NULL REFERENCES content_chunk(id),
    ordinal integer NOT NULL,
    PRIMARY KEY (section_id, ordinal)
);

CREATE TABLE IF NOT EXISTS document_chunk (
    document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_id bigint NOT NULL REFERENCES content_chunk(id),
    page_start integer,
    page_end integer,
    ordinal integer NOT NULL,
    PRIMARY KEY (document_id, ordinal)
);

CREATE INDEX IF NOT EXISTS section_chunk_by_chunk ON section_chunk (chunk_id);
CREATE INDEX IF NOT EXISTS document_chunk_by_chunk ON document_chunk (chunk_id);
