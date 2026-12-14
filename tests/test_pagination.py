"""Replay checks run in Chromium even if the decision service is offline."""

from pathlib import Path

from crawlstr.agents.pagination import CompiledPagination
from crawlstr.browser import AgentBrowser
from crawlstr.browser.actions import ClickAction


def test_numbered_control_stops_when_it_repeats_a_page(page, app_config):
    page.goto((Path(__file__).parent / "fixtures/numbered.html").as_uri())
    session = AgentBrowser(page, app_config)
    actions = ClickAction.from_context(session)
    second = next(a for a in actions if a.locator.inner_text() == "2")
    workflow = CompiledPagination(second, page.get_by_role("article"))
    assert workflow.replay()
    assert page.get_by_role("heading").all_text_contents() == [
        "Premios de fotografía",
        "Residencias artísticas",
    ]
    assert second.locator.is_enabled()
    assert not workflow.replay()
    assert page.get_by_role("heading").first.inner_text() == "Premios de fotografía"


def test_page_limit_does_not_trigger_one_more_click(page, app_config):
    page.goto((Path(__file__).parent / "fixtures/grants.html").as_uri())
    session = AgentBrowser(page, app_config)
    (advance,) = ClickAction.from_context(session)
    workflow = CompiledPagination(advance, page.get_by_role("article"))
    pages = [(number, len(list(rows))) for number, rows in workflow.iter_pages(1, 2)]
    assert pages == [(1, 5), (2, 2)]
    assert (
        page.get_by_role("heading", level=2).first.inner_text() == "River cleanup grant"
    )
    assert advance.locator.is_enabled()
