import httpx


class DecisionClient:
    def __init__(self, client: httpx.Client, model: str):
        self.client = client
        self.model = model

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

        answer = response.json()["answers"]["decision"]
        choice = answer["choice"]
        probability = answer["probabilities"][choice]

        print(f"Decision: {choice}")
        print(f"Probability: {probability:.2%}")
        print(f"Confidence: {answer['confidence']:.2%}")

        return choice

    def probability(self, state: dict, *, instructions: str) -> float:
        response = self.client.post(
            "systemone",
            json={
                "model": self.model,
                "state": state,
                "questions": {
                    "match": {
                        "type": "noul",
                        "instructions": instructions,
                    }
                },
            },
        )
        response.raise_for_status()
        return response.json()["answers"]["match"]["noul"]
