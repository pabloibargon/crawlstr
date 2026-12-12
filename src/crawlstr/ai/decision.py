import json
import logging
import os
from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache
from itertools import pairwise

import httpx

from ..config import ModelConfig
from .chunking import sentence_boundaries

logger = logging.getLogger(__name__)
MAX_DECISION_CANDIDATES = 255


class DecisionClient:
    def __init__(self, http: httpx.Client, config: ModelConfig):
        self._http = http
        self.model = config.model
        self.history_token_budget = config.history_token_budget
        self._tokenizer_available = config.api_key_env is None
        self._spans_available = True
        self._cached_decision = lru_cache(maxsize=256)(self._request_decision)
        self._cached_extract = lru_cache(maxsize=None)(self._request_extract)

    @classmethod
    @contextmanager
    def open(cls, config: ModelConfig) -> Generator["DecisionClient", None, None]:
        headers = {}
        if config.api_key_env:
            key = os.getenv(config.api_key_env)
            if not key:
                raise ValueError(
                    f"Missing API key environment variable: {config.api_key_env}"
                )
            headers["Authorization"] = f"Bearer {key}"
        with httpx.Client(
            base_url=config.base_url, timeout=config.timeout, headers=headers
        ) as http:
            yield cls(http, config)

    def count_tokens(self, content: str) -> int:
        if self._tokenizer_available:
            try:
                response = self._http.post(
                    self._http.base_url.join("../tokenize"),
                    json={
                        "model": self.model,
                        "content": content,
                        "add_special": False,
                        "parse_special": False,
                    },
                )
                response.raise_for_status()
                tokens = response.json()["tokens"]
                if not isinstance(tokens, list):
                    raise TypeError("Invalid tokenizer response")
                return len(tokens)
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                self._tokenizer_available = False
                logger.warning(
                    "Tokenizer unavailable; using conservative UTF-8 byte counts: %s",
                    exc,
                )

        return len(content.encode("utf-8"))

    def decide(
        self,
        state: dict,
        criteria: dict[str, str],
        *,
        instructions: str,
    ) -> str:
        if len(criteria) > MAX_DECISION_CANDIDATES:
            logger.error(
                "Decision has %d candidates; maximum is %d",
                len(criteria),
                MAX_DECISION_CANDIDATES,
            )
            raise ValueError("Too many candidates. Reduce the decision options.")

        payload = {
            "model": self.model,
            "state": state,
            "questions": {
                "decision": {
                    "type": "choice",
                    "instructions": instructions,
                    "criteria": criteria,
                }
            },
        }

        return self._cached_decision(json.dumps(payload, ensure_ascii=False))["choice"]

    def probabilities(
        self, state: dict, criteria: dict[str, str], instructions: str
    ) -> dict[str, float]:
        payload = {
            "model": self.model,
            "state": json.dumps(state, ensure_ascii=False),
            "questions": {
                "decision": {
                    "type": "choice",
                    "instructions": instructions,
                    "criteria": criteria,
                }
            },
        }
        return self._cached_decision(json.dumps(payload, ensure_ascii=False))[
            "probabilities"
        ]

    def extract(self, text: str, entity: str) -> list[dict]:
        return self._cached_extract(text, entity)

    def _request_extract(self, text: str, entity: str) -> list[dict]:
        if not self._spans_available:
            return self._extract_sentences(text, entity)
        payload = {
            "model": self.model,
            "state": text,
            "questions": {
                "extraction": {
                    "type": "spans",
                    "instructions": f"Extraction of: {entity}",
                    "max": 64,
                }
            },
        }
        response = self._http.post("systemone", json=payload)
        if (
            response.status_code == 400
            and "questions.extraction" in response.text
            and "must be one of" in response.text
        ):
            self._spans_available = False
            logger.info("Native spans unavailable; using sentence decisions")
            return self._extract_sentences(text, entity)
        response.raise_for_status()
        answer = response.json()["answers"]["extraction"]
        if answer.get("at_least"):
            raise RuntimeError("Span extraction reached its limit")
        return answer["spans"]

    def _extract_sentences(self, text: str, entity: str) -> list[dict]:
        boundaries = sentence_boundaries(text)
        sentences = []
        for start, end in pairwise(boundaries):
            while start < end and text[start].isspace():
                start += 1
            while end > start and text[end - 1].isspace():
                end -= 1
            if start < end:
                sentences.append((start, end))
        spans = []
        offset, batch_size = 0, 8
        while offset < len(sentences):
            batch = sentences[offset : offset + batch_size]
            state = {f"s{i}": text[start:end] for i, (start, end) in enumerate(batch)}
            questions = {
                key: {"type": "noul", "instructions": f"Does {key} specify {entity}?"}
                for key in state
            }
            response = self._http.post(
                "systemone",
                json={"model": self.model, "state": state, "questions": questions},
            )
            if (
                response.status_code == 400
                and "prompt is longer than the context length" in response.text
                and len(batch) > 1
            ):
                batch_size = len(batch) // 2
                continue
            response.raise_for_status()
            offset += len(batch)
            answers = response.json()["answers"]
            for i, (start, end) in enumerate(batch):
                probability = answers[f"s{i}"]["noul"]
                if probability > 0.30:
                    spans.append(
                        {
                            "text": text[start:end],
                            "span": [start, end],
                            "found": probability,
                        }
                    )
        return spans

    def _request_decision(self, serialized_payload: str) -> dict:
        payload = json.loads(serialized_payload)
        if logger.isEnabledFor(logging.DEBUG):
            estimated_tokens = self.count_tokens(serialized_payload)
            logger.debug(
                "Decision request: %d candidates | estimated payload tokens: %d%s",
                len(payload["questions"]["decision"]["criteria"]),
                estimated_tokens,
                "" if self._tokenizer_available else " (UTF-8 byte estimate)",
            )
        response = self._http.post("systemone", json=payload)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError:
            logger.error(
                "Decision request failed: HTTP %d | response: %s",
                response.status_code,
                response.text,
            )
            raise

        answer = response.json()["answers"]["decision"]
        choice = answer["choice"]
        probability = answer["probabilities"][choice]

        logger.info(
            "Decision: %s | probability: %.2f%% | confidence: %.2f%%",
            choice,
            probability * 100,
            answer.get("confidence", probability) * 100,
        )

        return answer
