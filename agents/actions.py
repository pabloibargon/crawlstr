from browser import Action, AgentBrowser, AgentBrowserException, Candidate
from decision import DecisionClient


def choose_action(
    client: DecisionClient,
    browser: AgentBrowser,
    goal: str,
    history: list[dict[str, str]],
    candidates: dict[str, Candidate],
    *,
    instructions: str,
) -> str:
    return client.decide(
        state={
            "goal": goal,
            "url": browser.page.url,
            "scope": "full page" if browser.is_root else "element",
            "page": browser.view,
            "recent_actions": history[-6:],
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
    try:
        outcome = browser.act(action, follow_unchanged_link=follow_unchanged_link)
    except AgentBrowserException as exc:
        succeeded = False
        outcome = str(exc)
        if exc.__cause__ is not None:
            print(exc.__cause__)

    print(f"Action outcome: {outcome}")
    history.append({"url": url, "action": description, "outcome": outcome})
    return succeeded
