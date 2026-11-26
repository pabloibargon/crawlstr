from pathlib import Path

import httpx
import yaml
from playwright.sync_api import TimeoutError

from agents.cookies import accept_cookies
from agents.information_blocks import find_information_blocks
from agents.navigation import navigate
from browser import AgentBrowser, FinishStatus
from decision import DecisionClient


def find_or_navigate(
    client: DecisionClient,
    browser: AgentBrowser,
    description: str,
    *,
    match_threshold: float,
    max_steps: int,
) -> list[str]:
    page = browser.page
    browser.reset()
    history = []
    last_checked_dom = None
    stopped = False

    for step in range(max_steps + 1):
        dom = page.evaluate("() => [location.href, document.body?.innerHTML ?? '']")
        if dom != last_checked_dom:
            last_checked_dom = dom
            browser.reset()
            blocks = find_information_blocks(
                page, client, description, match_threshold=match_threshold
            )
            if blocks:
                return blocks

        if stopped or step == max_steps:
            break

        print(f"\n--- Navigation step {step + 1}/{max_steps} ---")
        action = navigate(client, browser, description, history)
        if isinstance(action, FinishStatus):
            stopped = True
        elif action.verb == "click":
            try:
                page.wait_for_function(
                    """([url, html]) => location.href !== url ||
                        (document.body?.innerHTML ?? '') !== html""",
                    arg=dom,
                    timeout=3000,
                )
            except TimeoutError:
                pass

    if stopped:
        print("Navigation agent stopped without finding a matching group")
    else:
        print("Maximum number of navigation steps reached")
    return []


def main() -> None:
    config_path = Path(__file__).with_name("config.yml")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    llm = config["llm"]
    agent = config.get("agent", {})
    max_steps = agent.get("max_steps", 20)
    description = agent.get("information_description", "funding opportunities")

    url = agent.get(
        "start_url",
        "https://ec.europa.eu/info/funding-tenders/opportunities/"
        "portal/screen/opportunities/calls-for-proposals",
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

        blocks = find_or_navigate(
            client,
            browser,
            description,
            match_threshold=agent.get("information_match_threshold", 0.7),
            max_steps=agent.get("max_navigation_steps", 20),
        )
        print(f"Found {len(blocks)} information blocks")
        for index, block in enumerate(blocks, start=1):
            print(f"\n--- Block {index} ---")
            print(block)


if __name__ == "__main__":
    main()
