"""Goal-directed exploration of a site in one browser tab."""
import logging
from collections.abc import Callable, Sequence
from typing import TypeVar

from playwright.sync_api import TimeoutError

from browser import Action, AgentBrowser, Candidate
from browser.actions import Click, Search
from browser.document import DOMState
from decision import DecisionClient

from .actions import ActionSession
from .cookies import CookieConsent
from .routes import NavigationTrail

logger = logging.getLogger(__name__)
Result = TypeVar("Result")


class NavigationAgent:
    def __init__(self, client: DecisionClient, browser: AgentBrowser, cookies: CookieConsent):
        self.client = client
        self.browser = browser
        self.cookies = cookies

    def find(
        self,
        goal: str,
        check_page: Callable[[AgentBrowser], Result | None],
        *,
        instructions: str,
        max_steps: int,
        search_queries: Sequence[str] = (),
    ) -> Result | None:
        """Check each changed, available page until a check returns a result.

        The starting page and the page reached by the last allowed action are
        both checked. Inspection and backtracking consume navigation steps.
        """
        browser = self.browser
        page = browser.page
        document = browser.document
        if not document.check_availability():
            return None

        browser.view.reset()
        actions = ActionSession(self.client, browser, goal, instructions=instructions)
        trail = NavigationTrail()
        last_checked_dom = None
        cookie_document = None
        exhausted = False
        for step in range(max_steps + 1):
            dom = document.dom_state()
            if dom != last_checked_dom:
                dom = document.stabilize(dom)

            previous_response = document.response
            if not document.check_availability(retry=step < max_steps):
                if step == max_steps or not document.go_back(trail.last_url):
                    return None
                trail.forget_page_attempts(page.url)
                continue
            if document.response is not previous_response:
                dom = document.dom_state()

            if (document.origin, document.response) != cookie_document:
                logger.info("Checking cookies at %s", page.url)
                if self.cookies.ensure().status == "failed":
                    return None
                dom = document.stabilize()
                if document.failed_response is not None:
                    continue
                cookie_document = (document.origin, document.response)
                browser.view.reset()

            trail.visit(page.url)
            if dom != last_checked_dom:
                if last_checked_dom is not None and dom.url != last_checked_dom.url:
                    browser.view.reset()
                trail.forget_inspections()
                last_checked_dom = dom
                result = check_page(browser)
                if result is not None:
                    return result

            if exhausted or step == max_steps:
                break

            logger.info("Navigation step %d/%d", step + 1, max_steps)
            previous_url = trail.previous_url
            if previous_url is not None and document.is_unavailable(previous_url):
                previous_url = None
            candidate = trail.choose(actions, search_queries, previous_url)
            if candidate is not None:
                self._follow(actions, candidate, dom)
                continue

            if previous_url is None:
                # A pending DOM update can still satisfy the goal on the final check.
                exhausted = True
                continue
            departed = trail.abandon_current()
            if not document.go_back(previous_url):
                return None
            trail.forget_page_attempts(page.url)
            actions.record(
                departed, "Return to previous page", f"Returned to {previous_url} to explore another route",
            )

        logger.info("Navigation ended: %s", "no remaining actions" if exhausted else "step limit reached")
        return None

    def _follow(self, actions: ActionSession, candidate: Candidate[Action], before: DOMState) -> None:
        page = self.browser.page
        open_pages = set(page.context.pages)
        action = candidate.action
        actions.execute(
            action, candidate.description,
            follow_unchanged_link=isinstance(action, Click) and action.is_named_link,
        )
        if isinstance(action, (Click, Search)):
            try:
                self.browser.document.wait_for_dom_change(before, timeout=3000)
            except TimeoutError:
                logger.info("No URL or DOM change after navigation action")
            if page.url != before.url:
                logger.info("Navigated to %s", page.url)
            for opened in set(page.context.pages) - open_pages:
                logger.warning("Action opened a new tab: %s; still using the original tab", opened.url)
