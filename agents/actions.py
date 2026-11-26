"""Model decisions and action history for one browser task."""
import json
import logging
from collections.abc import Mapping

from browser import Action, AgentBrowser, AgentBrowserException, Candidate
from decision import DecisionClient

logger = logging.getLogger(__name__)


class ActionSession:
    def __init__(
        self, client: DecisionClient, browser: AgentBrowser, goal: str, *, instructions: str,
    ):
        self.client = client
        self.browser = browser
        self.goal = goal
        self.instructions = instructions
        self._entries: list[dict[str, str]] = []

    def record(self, url: str, action: str, outcome: str) -> None:
        self._entries.append({"url": url, "action": action, "outcome": outcome})

    def revise_last_outcome(self, outcome: str) -> None:
        self._entries[-1]["outcome"] = outcome

    def _recent_actions(self) -> list[dict[str, str]]:
        budget = self.client.history_token_budget
        if budget <= 0:
            return []
        start = len(self._entries)
        while start > 0:
            content = json.dumps(self._entries[start - 1:], ensure_ascii=False)
            if self.client.count_tokens(content) > budget:
                break
            start -= 1
        logger.debug(
            "Including %d/%d recent actions within history budget of %d tokens",
            len(self._entries) - start, len(self._entries), budget,
        )
        return self._entries[start:]

    def choose(self, candidates: Mapping[str, Candidate[object]]) -> str:
        view = self.browser.view
        return self.client.decide(
            state={
                "goal": self.goal,
                "url": self.browser.page.url,
                "scope": "full page" if view.is_root else "element",
                "page": view.text,
                "recent_actions": self._recent_actions(),
            },
            criteria={key: candidate.description for key, candidate in candidates.items()},
            instructions=self.instructions,
        )

    def execute(self, action: Action, description: str, *, follow_unchanged_link: bool = False) -> bool:
        url = self.browser.page.url
        logger.info("Executing action: %s", description)
        try:
            outcome = self.browser.act(action, follow_unchanged_link=follow_unchanged_link)
        except AgentBrowserException as exc:
            self.record(url, description, str(exc))
            logger.warning("Action failed: %s", exc)
            if exc.__cause__ is not None:
                logger.warning("Browser error: %s", exc.__cause__)
            return False

        self.record(url, description, outcome)
        logger.info("Action outcome: %s", outcome)
        return True
