"""Build navigation choices from the current view and the route taken so far."""
from collections.abc import Iterator, Sequence
from urllib.parse import urldefrag

from browser import Action, Candidate
from browser.actions import Click, Reset, Search

from .actions import ActionSession

NAVIGATION_ROLES = {"button", "link", "menuitem", "tab", "treeitem", "radio", "checkbox"}


class NavigationTrail:
    def __init__(self) -> None:
        self._path: list[str] = []
        self._exhausted: set[str] = set()
        self._attempts: set[tuple[str, str, str]] = set()

    def visit(self, url: str) -> None:
        if self.last_url != url:
            self._path.append(url)

    @property
    def last_url(self) -> str | None:
        return self._path[-1] if self._path else None

    @property
    def previous_url(self) -> str | None:
        return self._path[-2] if len(self._path) > 1 else None

    def abandon_current(self) -> str:
        url = self._path.pop()
        self._exhausted.add(url)
        return url

    def forget_page_attempts(self, url: str) -> None:
        # Backtracking may lose an in-page search or expanded section.
        page_url = urldefrag(url).url
        self._attempts = {attempt for attempt in self._attempts if attempt[0] != page_url}

    def forget_inspections(self) -> None:
        # DOM changes may reveal new details inside an unchanged summary.
        self._attempts = {attempt for attempt in self._attempts if not attempt[2].startswith("inspect_")}

    def choose(
        self, actions: ActionSession, queries: Sequence[str], previous_url: str | None,
    ) -> Candidate[Action] | None:
        """Select an untried action, or return None to leave this branch."""
        browser = actions.browser
        available = browser.view.observe(excluded_urls=self._exhausted)
        context = (urldefrag(browser.page.url).url, browser.view.text)
        options: dict[str, Candidate[Action | None]] = {
            key: candidate for key, candidate in _route_actions(available, queries)
            if (*context, key) not in self._attempts
        }
        if any(isinstance(candidate.action, Search) for candidate in options.values()):
            options = {
                key: candidate for key, candidate in options.items()
                if not _is_search_button(candidate.action)
            }

        if browser.view.is_root and previous_url is not None:
            options["back"] = Candidate(
                None, f"Return to {previous_url} to explore another route "
                "if no promising onward path remains.",
            )
        if not options:
            return None
        choice = next(iter(options)) if len(options) == 1 else actions.choose(options)
        selected = options[choice]
        if selected.action is None:
            return None
        if not isinstance(selected.action, Reset):
            self._attempts.add((*context, choice))
        return Candidate(selected.action, selected.description)


def _route_actions(
    available: dict[str, Candidate[Action]], queries: Sequence[str],
) -> Iterator[tuple[str, Candidate[Action]]]:
    # Preserve view order, then append submissions for the configured queries.
    for key, candidate in available.items():
        action = candidate.action
        if not isinstance(action, Click) or (action.role in NAVIGATION_ROLES and action.name is not None):
            yield key, candidate

    for candidate in available.values():
        action = candidate.action
        if not isinstance(action, Click):
            continue
        searchable = action.role == "searchbox" or (
            action.role == "textbox" and (action.name or "").casefold().startswith("search")
        )
        if searchable:
            field = candidate.description.removeprefix("Click ")
            for index, query in enumerate(queries, start=1):
                yield f"search_{action.reference}_{index}", Candidate(
                    Search(action.reference, query), f"Search for {query!r} using {field}",
                )


def _is_search_button(action: Action | None) -> bool:
    return (
        isinstance(action, Click) and action.role == "button"
        and (action.name or "").casefold() == "search"
    )
