"""Batch retrieval-document embeddings via Ollama or OpenAI-compatible endpoints."""

import logging
import os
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
        headers = {}
        if config.api_key_env:
            headers["Authorization"] = f"Bearer {os.environ[config.api_key_env]}"
        with httpx.Client(
            base_url=config.base_url, timeout=config.timeout, headers=headers
        ) as client:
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
            embeddings = self._embed_batch(batch)
            self._cache.update(dict(zip(batch, embeddings, strict=True)))
        return [self._cache[text] for text in texts]

    def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        if self.config.api_key_env:
            model = self.config.model
            if model == "@cf/google/embeddinggemma-2":
                # Workers AI's OpenAI adapter drops the input this model expects.
                response = self.client.post(f"../run/{model}", json={"input": batch})
            else:
                response = self.client.post(
                    "embeddings", json={"model": model, "input": batch}
                )
            response.raise_for_status()
            payload = response.json()
            rows = sorted(
                payload.get("result", payload)["data"], key=lambda row: row["index"]
            )
            return [row["embedding"] for row in rows]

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
        return response.json()["embeddings"]
