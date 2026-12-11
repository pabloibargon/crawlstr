"""Conservative sentence boundaries for source text."""

import re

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
