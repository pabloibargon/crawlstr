import logging

from playwright.sync_api import TimeoutError

from browser import AgentBrowser
from decision import DecisionClient

from .actions import ActionHistory
from .cookies import CookieConsent
from .information_blocks import find_information_blocks
from .navigation import NavigationTrail, navigate
from .pagination import PaginationAgent

logger = logging.getLogger(__name__)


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
    browser.view.reset()
    history = ActionHistory()
    cookies = CookieConsent(client, browser, max_agent_steps)
    trail = NavigationTrail()
    document = browser.document
    last_checked_dom = None
    cookie_document = None
    stopped = False

    for step in range(max_steps + 1):
        dom = document.dom_state()
        if dom != last_checked_dom:
            dom = document.wait_for_stable_dom(dom)
        if step < max_steps and browser.retry_rate_limited_document():
            dom = document.stabilize()
        response = document.response
        if response is not None and response.status >= 400:
            logger.warning("Navigation failed: HTTP %s at %s", response.status, response.url)
            document.remember_failed_response(response)
            previous_url = trail.last_url
            if step == max_steps or not browser.go_back(previous_url):
                return []
            trail.forget_page_attempts(page.url)
            continue

        if (document.origin, response) != cookie_document:
            logger.info("Checking cookies at %s", page.url)
            browser.view.reset()
            status = cookies.ensure()
            if status.status == "failed":
                return []

            dom = document.stabilize()
            if (
                document.response is not None
                and document.response.status >= 400
            ):
                continue
            cookie_document = (document.origin, document.response)
            browser.view.reset()

        trail.visit(page.url)

        if dom != last_checked_dom:
            if last_checked_dom is not None and dom[0] != last_checked_dom[0]:
                browser.view.reset()
            last_checked_dom = dom
            trail.forget_inspections()
            discovery = find_information_blocks(
                browser,
                client,
                description,
                record_definition=record_definition,
                record_exclusions=record_exclusions,
            )
            if discovery is not None:
                if discovery.collection is None or max_pagination_pages <= 1:
                    return list(discovery.page.blocks)
                pagination = PaginationAgent(
                    client, browser, description, discovery.collection, cookies, max_agent_steps,
                )
                return pagination.collect(discovery.page, max_pagination_pages)

        if stopped or step == max_steps:
            break

        logger.info("Navigation step %d/%d", step + 1, max_steps)
        previous_url = trail.previous_url(document)

        open_pages = set(page.context.pages)
        action = navigate(
            client,
            browser,
            description,
            history,
            trail,
            search_queries=search_queries,
            previous_url=previous_url,
        )
        if action is None or action.verb == "back":
            if previous_url is None:
                stopped = True
                continue

            exhausted_url = trail.abandon_current()
            logger.info("No matching records at %s; trying another route", exhausted_url)
            if not browser.go_back(previous_url):
                return []
            trail.forget_page_attempts(page.url)
            history.record(
                exhausted_url, "Return to previous page",
                f"Returned to {previous_url} after finding no matching records",
            )
        elif action.verb in {"click", "search"}:
            try:
                document.wait_for_dom_change(dom, timeout=3000)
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
