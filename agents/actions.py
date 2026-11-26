import json
import logging
from collections.abc import Mapping

from browser import Action, AgentBrowser, AgentBrowserException, Candidate
from decision import DecisionClient

logger = logging.getLogger(__name__)


class ActionHistory:
    """Recorded browser outcomes and the bounded suffix sent to the model."""

    def __init__(self) -> None:
        self._entries: list[dict[str, str]] = []

    def record(self, url: str, action: str, outcome: str) -> None:
        self._entries.append({"url": url, "action": action, "outcome": outcome})

    def revise_last_outcome(self, outcome: str) -> None:
        self._entries[-1]["outcome"] = outcome

    def recent(self, client: DecisionClient) -> list[dict[str, str]]:
        recent_actions = []
        if client.history_token_budget > 0:
            for index in range(len(self._entries) - 1, -1, -1):
                suffix = self._entries[index:]
                content = json.dumps(suffix, ensure_ascii=False)
                if client.count_tokens(content) > client.history_token_budget:
                    break
                recent_actions = suffix

        logger.debug(
            "Including %d/%d recent actions within history budget of %d tokens",
            len(recent_actions),
            len(self._entries),
            client.history_token_budget,
        )
        return recent_actions


def choose_action(
    client: DecisionClient,
    browser: AgentBrowser,
    goal: str,
    history: ActionHistory,
    candidates: Mapping[str, Candidate[object]],
    *,
    instructions: str,
) -> str:
    recent_actions = history.recent(client)
    return client.decide(
        state={
            "goal": goal,
            "url": browser.page.url,
            "scope": "full page" if browser.view.is_root else "element",
            "page": browser.view.text,
            "recent_actions": recent_actions,
        },
        criteria={key: candidate.description for key, candidate in candidates.items()},
        instructions=instructions,
    )


def execute_action(
    browser: AgentBrowser,
    action: Action,
    description: str,
    history: ActionHistory,
    *,
    follow_unchanged_link: bool = False,
) -> bool:
    url = browser.page.url
    succeeded = True
    logger.info("Executing action: %s", description)
    try:
        outcome = browser.act(action, follow_unchanged_link=follow_unchanged_link)
    except AgentBrowserException as exc:
        succeeded = False
        outcome = str(exc)
        logger.warning("Action failed: %s", outcome)
        if exc.__cause__ is not None:
            logger.warning("Browser error: %s", exc.__cause__)
    else:
        logger.info("Action outcome: %s", outcome)
    history.record(url, description, outcome)
    return succeeded
