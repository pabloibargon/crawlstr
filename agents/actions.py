import json
import logging

from browser import Action, AgentBrowser, AgentBrowserException, Candidate
from decision import DecisionClient

logger = logging.getLogger(__name__)


def choose_action(
    client: DecisionClient,
    browser: AgentBrowser,
    goal: str,
    history: list[dict[str, str]],
    candidates: dict[str, Candidate],
    *,
    instructions: str,
) -> str:
    recent_actions = []
    if client.history_token_budget > 0:
        for index in range(len(history) - 1, -1, -1):
            suffix = history[index:]
            content = json.dumps(suffix, ensure_ascii=False)
            if client.count_tokens(content) > client.history_token_budget:
                break
            recent_actions = suffix

    logger.debug(
        "Including %d/%d recent actions within history budget of %d tokens",
        len(recent_actions),
        len(history),
        client.history_token_budget,
    )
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
    history: list[dict[str, str]],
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
    history.append({"url": url, "action": description, "outcome": outcome})
    return succeeded
