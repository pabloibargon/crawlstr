from pathlib import Path
from time import monotonic

import httpx
import yaml
from playwright.sync_api import Page, TimeoutError

from agents.cookies import accept_cookies
from agents.information_blocks import find_information_blocks
from agents.navigation import navigate
from browser import AgentBrowser, FinishStatus
from decision import DecisionClient

DOM_STATE = "() => [location.href, document.body?.innerHTML ?? '']"
DOM_CHANGED = """([url, html]) => location.href !== url ||
    (document.body?.innerHTML ?? '') !== html"""


def wait_for_stable_dom(page: Page, dom: list[str]) -> list[str]:
    deadline = monotonic() + 5
    while (remaining := deadline - monotonic()) > 0:
        try:
            page.wait_for_function(
                DOM_CHANGED,
                arg=dom,
                polling=200,
                timeout=min(1000, remaining * 1000),
            )
        except TimeoutError:
            return dom
        dom = page.evaluate(DOM_STATE)
    return dom


def find_or_navigate(
    client: DecisionClient,
    browser: AgentBrowser,
    description: str,
    *,
    max_steps: int,
) -> list[str]:
    page = browser.page
    browser.reset()
    history = []
    attempted_actions: set[tuple[str, str]] = set()
    last_checked_dom = None
    stopped = False

    for step in range(max_steps + 1):
        dom = page.evaluate(DOM_STATE)
        if dom != last_checked_dom:
            dom = wait_for_stable_dom(page, dom)
        if dom != last_checked_dom:
            if last_checked_dom is not None and dom[0] != last_checked_dom[0]:
                browser.reset()
            last_checked_dom = dom
            attempted_actions.clear()
            blocks = find_information_blocks(page, client, description)
            if blocks:
                return blocks

        if stopped or step == max_steps:
            break

        print(f"\n--- Navigation step {step + 1}/{max_steps} ---")
        action = navigate(client, browser, description, history, attempted_actions)
        if isinstance(action, FinishStatus):
            stopped = True
        elif action.verb in {"click", "search"}:
            try:
                page.wait_for_function(
                    DOM_CHANGED,
                    arg=dom,
                    polling=200,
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
        AgentBrowser.open(
            url, action_interval_seconds=agent.get("action_interval_seconds", 3.0)
        ) as browser,
    ):
        client = DecisionClient(http, llm["model"])

        status = accept_cookies(client, browser, max_steps)
        if status.status == "failed":
            return

        blocks = find_or_navigate(
            client,
            browser,
            description,
            max_steps=agent.get("max_navigation_steps", 20),
        )
        print(f"Found {len(blocks)} information blocks")
        for index, block in enumerate(blocks, start=1):
            print(f"\n--- Block {index} ---")
            print(block)


if __name__ == "__main__":
    main()
