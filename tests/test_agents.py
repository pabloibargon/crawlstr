from dataclasses import replace
from pathlib import Path

from playwright.sync_api import Page

from crawlstr.agents.cookies import CookieAgent
from crawlstr.agents.pagination import PaginationAgent
from crawlstr.agents.records import RecordDiscoveryAgent
from crawlstr.ai.decision import DecisionClient
from crawlstr.browser import AgentBrowser
from crawlstr.browser.aria import AriaSnapshot
from crawlstr.browser.collection import compile_aria_collection
from crawlstr.browser.record_groups import record_groups
from crawlstr.config import AgentConfig, Config

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _open_fixture(page: Page, config: Config, filename: str) -> AgentBrowser:
    agent = AgentConfig(
        start_url=(FIXTURES / filename).as_uri(),
        description="funding opportunities",
        record_definition=(
            "An individual opportunity to apply for funding, such as a grant, "
            "fellowship or call for proposals. The record must describe an "
            "opportunity to apply, not a project that has already received funding."
        ),
        record_exclusions=[
            "Grant awards",
            "Directories of opportunities",
            "News articles",
        ],
    )
    page.goto(agent.start_url)
    return AgentBrowser(page, replace(config, agent=agent))


def test_cookie_consent_and_record_discovery(
    decision_client: DecisionClient, page: Page, app_config: Config
) -> None:
    browser = _open_fixture(page, app_config, "consent.html")
    consent = page.get_by_role("dialog", name="Cookie consent")
    assert consent.is_visible()

    assert CookieAgent(browser, decision_client, max_steps=4).loop()
    assert not consent.is_visible()

    records = RecordDiscoveryAgent(browser, decision_client, max_steps=4).loop()
    assert page.url == (FIXTURES / "grants.html").as_uri()
    assert [record.children[0].name for record in records] == [
        'heading "Forest restoration grant" [level=2]',
        'heading "Wetland restoration grant" [level=2]',
        'heading "Urban tree planting grant" [level=2]',
        'heading "Wildlife monitoring grant" [level=2]',
        'heading "Native seed grant" [level=2]',
    ]


def test_pagination_discovers_and_replays_next_page(
    decision_client: DecisionClient, page: Page, app_config: Config
) -> None:
    browser = _open_fixture(page, app_config, "grants.html")
    body = page.locator("body")
    snapshot = AriaSnapshot.read(body)
    group = next(
        group for group in record_groups(snapshot) if group[0].role == "article"
    )
    collection = compile_aria_collection(body, snapshot, group)
    assert collection is not None

    workflow = PaginationAgent(browser, decision_client, 4, collection).loop()
    assert workflow is not None and workflow.action is not None
    assert collection.get_by_role("heading").all_text_contents() == [
        "River cleanup grant",
        "Pollinator habitat grant",
    ]
    assert workflow.replay()
    assert collection.get_by_role("heading").all_text_contents() == [
        "Coastal restoration grant",
        "Community garden grant",
    ]
    assert not workflow.replay()
