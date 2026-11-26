from pathlib import Path
from time import monotonic
from urllib.parse import urldefrag, urlsplit

import httpx
import yaml
from playwright.sync_api import Error, Page, TimeoutError

from agents.cookies import accept_cookies
from agents.information_blocks import find_information_blocks
from agents.navigation import navigate
from browser import AgentBrowser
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


def return_to_previous_page(browser: AgentBrowser, previous_url: str | None) -> bool:
    page = browser.page
    if (
        previous_url is None
        or previous_url == page.url
        or previous_url in browser.failed_urls
        or urlsplit(previous_url).hostname in browser.rate_limited_hosts
    ):
        print("No safe previous page to return to; stopping navigation")
        return False

    browser.throttle()
    browser.document_response = None
    try:
        back_response = page.go_back(wait_until="domcontentloaded")
    except Error as exc:
        print(f"Could not return to previous page: {exc}")
        return False

    if back_response is not None:
        browser.document_response = back_response
    if (
        page.url != previous_url
        or (
            browser.document_response is not None
            and browser.document_response.status >= 400
        )
    ):
        print("Could not return to the expected available page; stopping navigation")
        return False

    print(f"Returned to {page.url}")
    browser.reset()
    return True


def find_or_navigate(
    client: DecisionClient,
    browser: AgentBrowser,
    description: str,
    *,
    search_queries: list[str],
    max_steps: int,
    max_cookie_steps: int,
) -> list[str]:
    page = browser.page
    browser.reset()
    history = []
    attempted_actions: set[tuple[str, str, str]] = set()
    exhausted_urls: set[str] = set()
    path: list[str] = []
    last_checked_dom = None
    cookie_document = None
    stopped = False

    for step in range(max_steps + 1):
        dom = page.evaluate(DOM_STATE)
        if dom != last_checked_dom:
            dom = wait_for_stable_dom(page, dom)
        if step < max_steps and browser.retry_rate_limited_document():
            dom = wait_for_stable_dom(page, page.evaluate(DOM_STATE))
        response = browser.document_response
        if response is not None and response.status >= 400:
            print(f"Navigation failed: HTTP {response.status} at {response.url}")
            browser.failed_urls.add(response.url)
            if response.status == 429:
                host = urlsplit(response.url).hostname
                if host is not None:
                    browser.rate_limited_hosts.add(host)
                    print(f"Rate-limited host excluded for this run: {host}")

            previous_url = path[-1] if path else None
            if step == max_steps or not return_to_previous_page(browser, previous_url):
                return []
            # Backtracking may lose an in-page search or an expanded results list.
            attempted_actions.difference_update(
                attempt for attempt in tuple(attempted_actions)
                if attempt[0] == urldefrag(page.url).url
            )
            continue

        document = (urlsplit(page.url)[:2], response)
        if document != cookie_document:
            print(f"\n--- Checking cookies at {page.url} ---")
            browser.reset()
            status = accept_cookies(client, browser, max_cookie_steps)
            if status.status == "failed":
                return []

            dom = wait_for_stable_dom(page, page.evaluate(DOM_STATE))
            if (
                browser.document_response is not None
                and browser.document_response.status >= 400
            ):
                continue
            cookie_document = (urlsplit(page.url)[:2], browser.document_response)
            browser.reset()

        if not path or path[-1] != page.url:
            path.append(page.url)

        if dom != last_checked_dom:
            if last_checked_dom is not None and dom[0] != last_checked_dom[0]:
                browser.reset()
            last_checked_dom = dom
            # A changed page can reveal new details inside an unchanged summary.
            # Keep interaction attempts, but let the agent inspect again.
            attempted_actions.difference_update(
                attempt for attempt in tuple(attempted_actions)
                if attempt[2].startswith("inspect_")
            )
            blocks = find_information_blocks(page, client, description)
            if blocks:
                return blocks

        if stopped or step == max_steps:
            break

        print(f"\n--- Navigation step {step + 1}/{max_steps} ---")
        previous_url = path[-2] if len(path) > 1 else None
        if previous_url in browser.failed_urls or (
            previous_url is not None
            and urlsplit(previous_url).hostname in browser.rate_limited_hosts
        ):
            previous_url = None

        open_pages = set(page.context.pages)
        action = navigate(
            client,
            browser,
            description,
            history,
            attempted_actions,
            search_queries=search_queries,
            exhausted_urls=exhausted_urls,
            previous_url=previous_url,
        )
        if action is None or action.verb == "back":
            if previous_url is None:
                stopped = True
                continue

            exhausted_url = path.pop()
            exhausted_urls.add(exhausted_url)
            print(f"No matching records at {exhausted_url}; trying another route")
            if not return_to_previous_page(browser, previous_url):
                return []
            # Allow reconstruction of the previous page's transient UI.
            attempted_actions.difference_update(
                attempt for attempt in tuple(attempted_actions)
                if attempt[0] == urldefrag(page.url).url
            )
            history.append({
                "url": exhausted_url,
                "action": "Return to previous page",
                "outcome": f"Returned to {previous_url} after finding no matching records",
            })
        elif action.verb in {"click", "search"}:
            try:
                page.wait_for_function(
                    DOM_CHANGED,
                    arg=dom,
                    polling=200,
                    timeout=3000,
                )
            except TimeoutError:
                print("No URL or DOM change after navigation action")
            if page.url != dom[0]:
                print(f"Navigated to {page.url}")
            for opened in page.context.pages:
                if opened not in open_pages:
                    print(f"Action opened a new tab: {opened.url}; still using the original tab")

    if stopped:
        print("No navigation actions remain without finding a matching group")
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
        client = DecisionClient(http, llm["model"])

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
            max_steps=agent.get("max_navigation_steps", 20),
            max_cookie_steps=max_steps,
        )
        print(f"Found {len(blocks)} information blocks")
        for index, block in enumerate(blocks, start=1):
            print(f"\n--- Block {index} ---")
            print(block)


if __name__ == "__main__":
    main()
