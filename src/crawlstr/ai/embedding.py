"""Batch retrieval-document embeddings via Ollama."""

import logging
from collections.abc import Generator, Sequence
from contextlib import contextmanager

import httpx

from ..config import EmbeddingConfig


class EmbeddingModel:
    def __init__(self, client: httpx.Client, config: EmbeddingConfig):
        self.client = client
        self.config = config
        self._cache: dict[str, list[float]] = {}

    @classmethod
    @contextmanager
    def open(cls, config: EmbeddingConfig) -> Generator["EmbeddingModel", None, None]:
        with httpx.Client(base_url=config.base_url, timeout=config.timeout) as client:
            yield cls(client, config)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        missing = list(dict.fromkeys(text for text in texts if text not in self._cache))
        for start in range(0, len(missing), 32):
            batch = missing[start : start + 32]
            logging.getLogger(__name__).info(
                "Embedding chunks %d–%d of %d",
                start + 1,
                start + len(batch),
                len(missing),
            )
            response = self.client.post(
                "api/embed",
                json={
                    "model": self.config.model,
                    "input": [f"title: none | text: {text}" for text in batch],
                    "dimensions": self.config.dimensions,
                    "truncate": False,
                },
            )
            response.raise_for_status()
            embeddings = response.json()["embeddings"]
            self._cache.update(dict(zip(batch, embeddings, strict=True)))
        return [self._cache[text] for text in texts]
