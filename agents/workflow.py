import logging
from urllib.parse import urldefrag, urlsplit

from playwright.sync_api import Error, TimeoutError

from browser import AgentBrowser
from decision import DecisionClient

from .cookies import accept_cookies
from .information_blocks import find_information_blocks
from .navigation import navigate
from .pagination import advance_page

logger = logging.getLogger(__name__)


def return_to_previous_page(browser: AgentBrowser, previous_url: str | None) -> bool:
    page = browser.page
    if (
        previous_url is None
        or previous_url == page.url
        or previous_url in browser.failed_urls
        or urlsplit(previous_url).hostname in browser.rate_limited_hosts
    ):
        logger.warning("No safe previous page to return to; stopping navigation")
        return False

    browser.throttle()
    browser.document_response = None
    try:
        back_response = page.go_back(wait_until="domcontentloaded")
    except Error as exc:
        logger.warning("Could not return to previous page: %s", exc)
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
        logger.warning("Could not return to the expected available page; stopping navigation")
        return False

    logger.info("Returned to %s", page.url)
    browser.reset()
    return True


def collect_paginated_blocks(
    client: DecisionClient,
    browser: AgentBrowser,
    description: str,
    blocks: list[str],
    *,
    max_pages: int,
    max_agent_steps: int,
    record_definition: str | None,
    record_exclusions: list[str] | None,
) -> list[str]:
    collected = list(blocks)
    seen = set(blocks)
    history = []

    for page_number in range(2, max_pages + 1):
        try:
            before = browser.evaluate("dom_state")
            document = (urlsplit(browser.page.url)[:2], browser.document_response)
            if not advance_page(
                client, browser, description, history, max_steps=max_agent_steps
            ):
                break

            try:
                browser.wait_for_dom_change(before, timeout=3000)
            except TimeoutError:
                logger.warning("Pagination did not change the page; stopping")
                break

            dom = browser.wait_for_stable_dom(browser.evaluate("dom_state"))
            if browser.retry_rate_limited_document():
                dom = browser.wait_for_stable_dom(browser.evaluate("dom_state"))
            response = browser.document_response
            if response is not None and response.status >= 400:
                logger.warning("Pagination failed: HTTP %s at %s", response.status, response.url)
                break

            if document != (urlsplit(browser.page.url)[:2], response):
                browser.reset()
                status = accept_cookies(client, browser, max_agent_steps)
                if status.status == "failed":
                    logger.warning("Cookie check failed during pagination; stopping")
                    break
                dom = browser.wait_for_stable_dom(browser.evaluate("dom_state"))
                response = browser.document_response
                if response is not None and response.status >= 400:
                    logger.warning("Pagination failed: HTTP %s at %s", response.status, response.url)
                    break

            if dom == before:
                logger.warning("Pagination returned to the same page; stopping")
                break

            logger.info("Discovering information blocks on page %d/%d", page_number, max_pages)
            page_blocks = find_information_blocks(
                browser,
                client,
                description,
                record_definition=record_definition,
                record_exclusions=record_exclusions,
            )
        except Error as exc:
            logger.warning("Browser error during pagination: %s", exc)
            break

        if not page_blocks:
            logger.info("No matching information blocks on the next page; stopping pagination")
            break

        count = len(collected)
        for block in page_blocks:
            if block not in seen:
                collected.append(block)
                seen.add(block)

        if len(collected) == count:
            logger.info("Pagination returned no new information blocks; stopping")
            break

        logger.info("Collected %d new information blocks from page %d (%d total)",
                    len(collected) - count, page_number, len(collected))
    else:
        if max_pages > 1:
            logger.info("Maximum pagination page count reached: %d", max_pages)

    return collected


def find_or_navigate(
    client: DecisionClient,
    browser: AgentBrowser,
    description: str,
    *,
    search_queries: list[str],
    max_steps: int,
    max_agent_steps: int,
    max_pagination_pages: int = 20,
    record_definition: str | None = None,
    record_exclusions: list[str] | None = None,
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
        dom = browser.evaluate("dom_state")
        if dom != last_checked_dom:
            dom = browser.wait_for_stable_dom(dom)
        if step < max_steps and browser.retry_rate_limited_document():
            dom = browser.wait_for_stable_dom(browser.evaluate("dom_state"))
        response = browser.document_response
        if response is not None and response.status >= 400:
            logger.warning("Navigation failed: HTTP %s at %s", response.status, response.url)
            browser.failed_urls.add(response.url)
            if response.status == 429:
                host = urlsplit(response.url).hostname
                if host is not None:
                    browser.rate_limited_hosts.add(host)
                    logger.warning("Rate-limited host excluded for this run: %s", host)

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
            logger.info("Checking cookies at %s", page.url)
            browser.reset()
            status = accept_cookies(client, browser, max_agent_steps)
            if status.status == "failed":
                return []

            dom = browser.wait_for_stable_dom(browser.evaluate("dom_state"))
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
            blocks = find_information_blocks(
                browser,
                client,
                description,
                record_definition=record_definition,
                record_exclusions=record_exclusions,
            )
            if blocks:
                return collect_paginated_blocks(
                    client,
                    browser,
                    description,
                    blocks,
                    max_pages=max_pagination_pages,
                    max_agent_steps=max_agent_steps,
                    record_definition=record_definition,
                    record_exclusions=record_exclusions,
                )

        if stopped or step == max_steps:
            break

        logger.info("Navigation step %d/%d", step + 1, max_steps)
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
            logger.info("No matching records at %s; trying another route", exhausted_url)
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
                browser.wait_for_dom_change(dom, timeout=3000)
            except TimeoutError:
                logger.info("No URL or DOM change after navigation action")
            if page.url != dom[0]:
                logger.info("Navigated to %s", page.url)
            for opened in page.context.pages:
                if opened not in open_pages:
                    logger.warning("Action opened a new tab: %s; still using the original tab", opened.url)

    if stopped:
        logger.info("No navigation actions remain without finding a matching group")
    else:
        logger.warning("Maximum number of navigation steps reached")
    return []
