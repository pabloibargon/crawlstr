import json
import logging
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)


class DecisionClient:
    def __init__(
        self,
        client: httpx.Client,
        model: str,
        *,
        trace_path: Path | None = None,
        history_token_budget: int = 512,
    ):
        self.client = client
        self.model = model
        self.trace_path = trace_path
        self.history_token_budget = history_token_budget
        self._tokenizer_available = True
        if trace_path is not None:
            trace_path.parent.mkdir(parents=True, exist_ok=True)

    def count_tokens(self, content: str) -> int:
        if self._tokenizer_available:
            try:
                response = self.client.post(
                    self.client.base_url.join("../tokenize"),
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
                    raise ValueError("Invalid tokenizer response")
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
        if len(criteria) > 255:
            logger.error("Decision has %d candidates; maximum is 255", len(criteria))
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

        estimated_tokens = self.count_tokens(json.dumps(payload, ensure_ascii=False))
        logger.info(
            "Decision request: %d candidates | estimated payload tokens: %d%s",
            len(criteria),
            estimated_tokens,
            "" if self._tokenizer_available else " (UTF-8 byte estimate)",
        )
        response = self.client.post("systemone", json=payload)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError:
            logger.error(
                "Decision request failed: HTTP %d | response: %s",
                response.status_code,
                response.text,
            )
            raise

        result = response.json()
        if self.trace_path is not None:
            with self.trace_path.open("a", encoding="utf-8") as trace:
                trace.write(json.dumps({"request": payload, "response": result}, ensure_ascii=False) + "\n")

        answer = result["answers"]["decision"]
        choice = answer["choice"]
        probability = answer["probabilities"][choice]

        logger.info(
            "Decision: %s | probability: %.2f%% | confidence: %.2f%%",
            choice,
            probability * 100,
            answer["confidence"] * 100,
        )

        return choice
