"""Document and chunk provenance checks, independent of browser and model services."""

import itertools
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document

from crawlstr.ai.chunking import Chunker, block_boundaries, sentence_boundaries
from crawlstr.config import ChunkingConfig
from crawlstr.records.documents import DocumentText, extract_document
from crawlstr.records.ingestion import _document_chunks


@pytest.fixture
def conditions():
    return (Path(__file__).parent / "fixtures/portal/conditions.txt").read_text()


@pytest.mark.parametrize("size, hard_limit", [(45, 70), (100, 120), (500, 600)])
def test_ranges_cover_input_once_and_respect_hard_limit(conditions, size, hard_limit):
    # A long identifier from a PDF may have no whitespace at all.
    text = conditions + "X" * 250
    chunker = Chunker(ChunkingConfig(size=size, hard_limit=hard_limit))
    ranges = list(chunker.ranges(text))
    assert ranges[0][0] == 0 and ranges[-1][1] == len(text)
    assert all(0 < right - left <= hard_limit for left, right in ranges)
    assert all(a[1] == b[0] for a, b in itertools.pairwise(ranges))
    assert list(chunker.split(text)) == [
        text[i:j].strip() for i, j in ranges if text[i:j].strip()
    ]


def test_bullets_stay_with_their_introduction(conditions):
    points = block_boundaries(conditions)
    blocks = [conditions[a:b].strip() for a, b in itertools.pairwise(points)]
    assert blocks[1] == "Diruz lagundu daitezkeen gastuak:\n- Makineria berria."
    assert blocks[2] == "- Softwarea eta aholkularitza."


def test_decimal_amounts_and_titles_do_not_break_sentences(conditions):
    points = sentence_boundaries(conditions)
    assert conditions.index("El pressupost") in points
    assert conditions.index("Submit") in points
    assert conditions.index("Silva") not in points
    assert conditions.index("000") not in points


def test_pdf_page_gaps_and_page_ranges(conditions):
    parts = iter(
        [
            DocumentText(conditions.strip(), 2),
            DocumentText("Annex I", 3),
            DocumentText("Annex II", 5),
        ]
    )
    assert list(_document_chunks(parts, Chunker(ChunkingConfig()))) == [
        (conditions.strip() + "\nAnnex I", 2, 3),
        ("Annex II", 5, 5),
    ]


def test_docx_preserves_table_in_body_order():
    document = Document()
    document.add_heading("Campaña 2027", level=1)
    document.add_paragraph("  ")
    table = document.add_table(rows=2, cols=2)
    for row, values in zip(
        table.rows, [("Concepto", "Límite"), ("Equipamiento", "30.000 €")], strict=True
    ):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    document.add_paragraph("Anexo de justificación")
    data = BytesIO()
    document.save(data)
    assert list(extract_document(data.getvalue(), "docx")) == [
        DocumentText(
            "Campaña 2027\nConcepto | Límite\nEquipamiento | 30.000 €\nAnexo de justificación"
        )
    ]
