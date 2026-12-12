"""Split text into bounded chunks at natural text boundaries."""

import itertools
import re
from collections.abc import Iterator

from ..config import ChunkingConfig

BULLET = re.compile(r"^[ \t]*(?:[•–−*\-]|\d+[.)]|[a-zA-Z][.)])\s+")
LINE_END = re.compile(r"[.!?][\"'’”)]*$")


def block_boundaries(text: str) -> list[int]:
    """Find logical blocks, keeping list introductions and items together."""
    points = [0]
    previous = ""
    offset = 0
    blank = False
    in_list = False
    for line in text.splitlines(keepends=True):
        content = line.strip()
        start = offset
        offset += len(line)
        if not content:
            blank = True
            continue
        bullet = bool(BULLET.match(line))
        if previous:
            if (bullet and (in_list or previous.endswith(":"))) or (
                in_list and not blank and not bullet and line[0] in " \t"
            ):
                pass
            elif bullet or (blank or LINE_END.search(previous)):
                points.append(start)
                in_list = False
        if bullet:
            in_list = True
        previous = content
        blank = False
    if points[-1] != len(text):
        points.append(len(text))
    return points


class Chunker:
    def __init__(self, config: ChunkingConfig):
        if config.size <= 0 or config.hard_limit < config.size:
            raise ValueError(
                "Chunk size must be positive and no larger than hard limit"
            )
        self.size = config.size
        self.hard_limit = config.hard_limit

    def split(self, text: str) -> Iterator[str]:
        for start, end in self.ranges(text):
            if chunk := text[start:end].strip():
                yield chunk

    def ranges(self, text: str) -> Iterator[tuple[int, int]]:
        """Return contiguous, non-overlapping offsets into the original text."""
        points = block_boundaries(text)
        start = end = 0
        for left, right in itertools.pairwise(points):
            block = text[left:right]
            boundaries = (
                [left + point for point in sentence_boundaries(block)]
                if right - left > self.hard_limit
                else [left, right]
            )
            for unit_start, unit_end in itertools.pairwise(boundaries):
                while unit_end - unit_start > self.hard_limit:
                    limit = unit_start + self.hard_limit
                    cut = max(
                        text.rfind(" ", unit_start + self.hard_limit // 2, limit + 1),
                        text.rfind("\n", unit_start + self.hard_limit // 2, limit + 1),
                    )
                    cut = cut if cut > unit_start else limit
                    if end > start:
                        yield start, end
                    yield unit_start, cut
                    start = end = unit_start = cut
                if end > start and unit_end - start > self.size:
                    yield start, end
                    start = unit_start
                end = unit_end
        if end > start:
            yield start, end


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
            if not ABBREVIATION.search(
                text[max(0, match.start() - 32) : match.start() + 1]
            )
        ]
        + [len(text)]
    )
