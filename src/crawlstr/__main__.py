import logging
from pathlib import Path

from .agents.cookies import CookieAgent
from .agents.records import RecordDiscoveryAgent
from .browser import AgentBrowser
from .config import Config
from .decision import DecisionClient


def main() -> None:
    config = Config.load(Path(__file__).with_name("config.yml"))
    logging.basicConfig(level=config.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with DecisionClient.open(config.model) as client, AgentBrowser.open(config) as browser:
        finished = CookieAgent(browser, client, config.agent.max_steps).loop()
        logging.info("Cookie agent finished: %s", finished)
        if finished:
            discovery = RecordDiscoveryAgent(browser, client, config.agent.max_navigation_steps)
            records = discovery.loop()
            if records:
                logging.info("Discovered %d records", len(records))
            else:
                logging.info("No matching records found")


if __name__ == "__main__":
    main()
