from pathlib import Path

import httpx
import yaml

from agents.workflow import find_or_navigate
from browser import AgentBrowser
from decision import DecisionClient


def main() -> None:
    config_path = Path(__file__).with_name("config.yml")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    llm = config["llm"]
    agent = config.get("agent", {})
    max_steps = agent.get("max_steps", 20)
    description = agent.get("information_description", "funding opportunities")

    url = agent.get("start_url", "https://ec.europa.eu/")

    with (
        httpx.Client(
            base_url=llm["base_url"].rstrip("/") + "/",
            timeout=llm.get("timeout", 60),
        ) as http,
        AgentBrowser.open(
            url,
            action_interval_seconds=agent.get("action_interval_seconds", 3.0),
            max_retry_after_seconds=agent.get("max_retry_after_seconds", 60.0),
        ) as browser,
    ):
        trace_path = llm.get("decision_trace")
        client = DecisionClient(
            http,
            llm["model"],
            trace_path=config_path.parent / trace_path if trace_path else None,
        )

        browser.retry_rate_limited_document()
        response = browser.document_response
        if response is not None and response.status >= 400:
            print(f"Starting page unavailable: HTTP {response.status} at {response.url}")
            return

        blocks = find_or_navigate(
            client,
            browser,
            description,
            search_queries=agent.get("search_queries", [description]),
            record_definition=agent.get("record_definition"),
            record_exclusions=agent.get("record_exclusions"),
            max_steps=agent.get("max_navigation_steps", 20),
            max_cookie_steps=max_steps,
        )
        print(f"Found {len(blocks)} information blocks")
        for index, block in enumerate(blocks, start=1):
            print(f"\n--- Block {index} ---")
            print(block)


if __name__ == "__main__":
    main()
