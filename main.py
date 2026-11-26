import logging
from pathlib import Path

from agents.workflow import find_or_navigate
from browser import AgentBrowser
from config import Config
from decision import DecisionClient

logger = logging.getLogger(__name__)


def main() -> None:
    config = Config.load(Path(__file__).with_name("config.yml"))
    logging.basicConfig(
        level=config.log_level,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    with (
        DecisionClient.open(config.model) as client,
        AgentBrowser.open(config.agent) as browser,
    ):
        blocks = find_or_navigate(client, browser, config.agent)
        logger.info("Found %d information blocks", len(blocks))
        for index, block in enumerate(blocks, start=1):
            logger.info("Block %d:\n%s", index, block)


if __name__ == "__main__":
    main()
