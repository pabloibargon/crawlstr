"""Split text into overlapping character windows."""

import re
from collections.abc import Iterator

from ..config import ChunkingConfig


class Chunker:
    def __init__(self, config: ChunkingConfig):
        if not 0 <= config.overlap < config.size:
            raise ValueError("Chunk overlap must be smaller than the chunk size")
        self.size = config.size
        self.overlap = config.overlap

    def split(self, text: str) -> Iterator[str]:
        text = text.strip()
        start = 0
        while start < len(text):
            end = min(start + self.size, len(text))
            if end < len(text):
                minimum = start + max(self.size // 2, self.overlap + 1)
                boundary = max(
                    text.rfind(" ", minimum, end), text.rfind("\n", minimum, end)
                )
                if boundary != -1:
                    end = boundary
            if chunk := text[start:end].strip():
                yield chunk
            if end == len(text):
                break
            start = end - self.overlap


BOUNDARY = re.compile(r"[.!?](?:[\"'’”)]*)\s+(?=[A-Z0-9‘“(•])")
ABBREVIATION = re.compile(
    r"(?:\b(?:e\.g|i\.e|etc|Dr|Mr|Mrs|Ms|Prof|St|No|vs|Fig|al)\.|\b[A-Z]\.)$",
    re.IGNORECASE,
)


def sentence_boundaries(text: str) -> list[int]:
    return (
        [0]
        + [
            match.end()
            for match in BOUNDARY.finditer(text)
            if not ABBREVIATION.search(text[: match.start() + 1])
        ]
        + [len(text)]
    )
