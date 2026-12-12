"""Structured JSON generation via Ollama."""

import json
from collections.abc import Generator
from contextlib import contextmanager

import httpx

from ..config import GenerationConfig


class GenerationClient:
    def __init__(self, http: httpx.Client, config: GenerationConfig):
        self._http = http
        self.config = config

    @classmethod
    @contextmanager
    def open(
        cls, config: GenerationConfig
    ) -> Generator["GenerationClient", None, None]:
        with httpx.Client(base_url=config.base_url, timeout=config.timeout) as http:
            yield cls(http, config)

    def generate(
        self,
        data: str | dict,
        schema: dict,
        *,
        instructions: str | None = None,
        options: dict | None = None,
    ) -> dict:
        messages = []
        if instructions is not None:
            messages.append({"role": "system", "content": instructions})
        content = (
            data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        )
        messages.append({"role": "user", "content": content})
        response = self._http.post(
            "api/chat",
            json={
                "model": self.config.model,
                "stream": False,
                "think": False,
                "format": schema,
                "options": {
                    "temperature": 0.1,
                    "seed": 42,
                    "num_ctx": self.config.context,
                    "num_predict": 2048,
                    **(options or {}),
                },
                "messages": messages,
            },
        )
        response.raise_for_status()
        result = response.json()
        if result.get("done_reason") == "length":
            raise RuntimeError("Ollama generation was truncated")
        return json.loads(result["message"]["content"])
