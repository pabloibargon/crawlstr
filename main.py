import logging
from pathlib import Path

import httpx
import yaml

from agents.workflow import find_or_navigate
from browser import AgentBrowser
from decision import DecisionClient

logger = logging.getLogger(__name__)


def main() -> None:
    config_path = Path(__file__).with_name("config.yml")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    logging.basicConfig(
        level=config.get("logging", {}).get("level", "INFO").upper(),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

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
            history_token_budget=llm.get("history_token_budget", 512),
        )

        browser.retry_rate_limited_document()
        response = browser.document.response
        if response is not None and response.status >= 400:
            logger.error("Starting page unavailable: HTTP %s at %s", response.status, response.url)
            return

        blocks = find_or_navigate(
            client,
            browser,
            description,
            search_queries=agent.get("search_queries", [description]),
            record_definition=agent.get("record_definition"),
            record_exclusions=agent.get("record_exclusions"),
            max_steps=agent.get("max_navigation_steps", 20),
            max_agent_steps=max_steps,
            max_pagination_pages=agent.get("max_pagination_pages", 20),
        )
        logger.info("Found %d information blocks", len(blocks))
        for index, block in enumerate(blocks, start=1):
            logger.info("Block %d:\n%s", index, block)


if __name__ == "__main__":
    main()
