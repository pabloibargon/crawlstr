import logging
from pathlib import Path

import httpx

from agents.workflow import find_or_navigate
from browser import AgentBrowser
from config import Settings
from decision import DecisionClient

logger = logging.getLogger(__name__)


def main() -> None:
    settings = Settings.load(Path(__file__).with_name("config.yml"))
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    model = settings.model
    agent = settings.agent
    with (
        httpx.Client(base_url=model.base_url, timeout=model.timeout) as http,
        AgentBrowser.open(
            agent.start_url,
            action_interval_seconds=agent.action_interval_seconds,
            max_retry_after_seconds=agent.max_retry_after_seconds,
        ) as browser,
    ):
        client = DecisionClient(
            http, model.model,
            trace_path=model.trace_path,
            history_token_budget=model.history_token_budget,
        )

        browser.retry_rate_limited_document()
        response = browser.document.response
        if response is not None and response.status >= 400:
            logger.error("Starting page unavailable: HTTP %s at %s", response.status, response.url)
            return

        blocks = find_or_navigate(client, browser, agent)
        logger.info("Found %d information blocks", len(blocks))
        for index, block in enumerate(blocks, start=1):
            logger.info("Block %d:\n%s", index, block)


if __name__ == "__main__":
    main()
