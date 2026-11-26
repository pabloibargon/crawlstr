import json
from pathlib import Path

import httpx


class DecisionClient:
    def __init__(
        self,
        client: httpx.Client,
        model: str,
        *,
        trace_path: Path | None = None,
    ):
        self.client = client
        self.model = model
        self.trace_path = trace_path
        if trace_path is not None:
            trace_path.parent.mkdir(parents=True, exist_ok=True)

    def decide(
        self,
        state: dict,
        criteria: dict[str, str],
        *,
        instructions: str,
    ) -> str:
        if len(criteria) > 255:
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

        response = self.client.post("systemone", json=payload)
        response.raise_for_status()

        result = response.json()
        if self.trace_path is not None:
            with self.trace_path.open("a", encoding="utf-8") as trace:
                trace.write(json.dumps({"request": payload, "response": result}, ensure_ascii=False) + "\n")

        answer = result["answers"]["decision"]
        choice = answer["choice"]
        probability = answer["probabilities"][choice]

        print(f"Decision: {choice}")
        print(f"Probability: {probability:.2%}")
        print(f"Confidence: {answer['confidence']:.2%}")

        return choice
