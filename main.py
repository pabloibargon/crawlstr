from pathlib import Path

import httpx
import yaml

from agents.cookies import accept_cookies
from agents.information_blocks import find_information_blocks
from browser import AgentBrowser
from decision import DecisionClient


def main() -> None:
    config_path = Path(__file__).with_name("config.yml")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    llm = config["llm"]
    agent = config.get("agent", {})
    max_steps = agent.get("max_steps", 20)
    description = agent.get("information_description", "funding opportunities")

    url = (
        "https://ec.europa.eu/info/funding-tenders/opportunities/"
        "portal/screen/opportunities/calls-for-proposals"
    )

    with (
        httpx.Client(
            base_url=llm["base_url"].rstrip("/") + "/",
            timeout=llm.get("timeout", 60),
        ) as http,
        AgentBrowser.open(url) as browser,
    ):
        client = DecisionClient(http, llm["model"])

        status = accept_cookies(client, browser, max_steps)
        if status.status == "failed":
            return

        blocks = find_information_blocks(
            browser.page,
            client,
            description,
            match_threshold=agent.get("information_match_threshold", 0.7),
        )
        print(f"Found {len(blocks)} information blocks")
        for index, block in enumerate(blocks, start=1):
            print(f"\n--- Block {index} ---")
            print(block)


if __name__ == "__main__":
    main()
