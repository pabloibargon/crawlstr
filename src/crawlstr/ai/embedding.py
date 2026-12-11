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

    @classmethod
    @contextmanager
    def open(cls, config: EmbeddingConfig) -> Generator["EmbeddingModel", None, None]:
        with httpx.Client(base_url=config.base_url, timeout=config.timeout) as client:
            yield cls(client, config)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        embeddings: list[list[float]] = []
        for start in range(0, len(texts), 32):
            logging.getLogger(__name__).info(
                "Embedding chunks %d–%d of %d",
                start + 1,
                min(start + 32, len(texts)),
                len(texts),
            )
            response = self.client.post(
                "api/embed",
                json={
                    "model": self.config.model,
                    "input": [
                        f"title: none | text: {text}"
                        for text in texts[start : start + 32]
                    ],
                    "dimensions": self.config.dimensions,
                    "truncate": False,
                },
            )
            response.raise_for_status()
            embeddings.extend(response.json()["embeddings"])
        return embeddings
