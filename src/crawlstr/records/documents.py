"""Extract text from the bytes of a referenced document."""

from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO

from docx import Document
from docx.table import Table
from pypdf import PdfReader


@dataclass(frozen=True)
class DocumentText:
    text: str
    page: int | None = None


def extract_document(data: bytes, format: str) -> Iterator[DocumentText]:
    """Yield PDF page text or the ordered body text of a DOCX."""
    stream = BytesIO(data)
    if format == "pdf":
        for number, page in enumerate(PdfReader(stream).pages, 1):
            if text := page.extract_text().replace("\x00", "").strip():
                yield DocumentText(text, number)
    elif format == "docx":
        blocks = []
        for block in Document(stream).iter_inner_content():
            if isinstance(block, Table):
                blocks.extend(
                    " | ".join(cell.text for cell in row.cells) for row in block.rows
                )
            elif block.text.strip():
                blocks.append(block.text)
        if text := "\n".join(blocks).replace("\x00", "").strip():
            yield DocumentText(text)
    else:
        raise ValueError(f"Unsupported document format {format!r}")
