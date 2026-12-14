import pytest

from crawlstr.agents.records import RecordDiscoveryAgent
from crawlstr.ai.decision import DecisionClient
from crawlstr.browser import AgentBrowser
from crawlstr.browser.actions import ClickAction
from crawlstr.browser.aria import AriaSnapshot
from crawlstr.browser.render import Renderer


@pytest.fixture
def snapshot(references_page) -> AriaSnapshot:
    return AriaSnapshot.from_locator(references_page.locator("body"))


def test_references_resolve_in_document_order(snapshot):
    assert list(snapshot.references) == [1, 2, 3, 4]
    assert [
        (item.role, locator.get_attribute("id"))
        for item, locator in snapshot.references.values()
    ] == [
        ("button", "first"),
        ("button", "second"),
        ("link", "details"),
        ("button", None),
    ]


def test_text_rendering(snapshot: AriaSnapshot):
    view = Renderer().render(snapshot).text
    assert 'button "Open" [ref=1]' in view
    assert 'button "Open" [ref=2]' in view
    assert 'link "Details" [ref=3]' in view
    assert 'button "Unavailable" [disabled]' in view
    assert "[ref=4]" not in view


def test_omitted_links_are_not_offered_as_actions(page, app_config):
    items = "".join(
        f'<li><a id="item-{i}" href="#item-{i}">Details</a></li>' for i in range(12)
    )
    page.set_content(f"<ul>{items}</ul>")
    browser = AgentBrowser(page, app_config)
    view = browser.render()

    resolved_links = [
        locator.get_attribute("id")
        for item, locator in browser.aria_snapshot.references.values()
        if item.role == "link"
    ]
    assert resolved_links == [f"item-{i}" for i in range(12)]
    assert "[Omitted 2 intermediate items]" in view.text

    with DecisionClient.open(app_config.model) as client:
        agent = RecordDiscoveryAgent(browser, client, max_steps=1)
        actions = agent.build_actions(view)
    assert [
        action.locator.get_attribute("id")
        for action in actions.values()
        if isinstance(action, ClickAction)
    ] == resolved_links[:5] + resolved_links[-5:]
    assert "reset" in actions
