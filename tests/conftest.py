from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

from crawlstr.ai.decision import DecisionClient
from crawlstr.config import Config


@pytest.fixture(scope="session")
def app_config() -> Config:
    return Config.from_mapping(
        {
            "llm": {"base_url": "http://127.0.0.1:11434/v1", "model": "d1:2b"},
            "agent": {
                "start_url": "https://example.com",
                "description": "funding opportunities",
                "record_definition": None,
                "record_exclusions": None,
            },
            "browser": {
                "action_interval_seconds": 0,
                "max_retry_after_seconds": 60,
                "global_timeout": 30000,
            },
        }
    )


@pytest.fixture(scope="session")
def decision_client(app_config: Config) -> Iterator[DecisionClient]:
    with DecisionClient.open(app_config.model) as client:
        try:
            client.decide(
                state={},
                criteria={"ready": "The server is ready.", "other": "Other."},
                instructions="Choose ready.",
            )
        except httpx.RequestError as exc:
            pytest.skip(
                f"Decision server unavailable at {app_config.model.base_url}: {exc}"
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {404, 405, 502, 503, 504}:
                pytest.skip(f"SystemOne endpoint unavailable: {exc}")
            raise
        yield client


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    page = browser.new_page()
    yield page
    page.close()


@pytest.fixture
def references_page(page):
    fixture = Path(__file__).parent / "fixtures" / "references.html"
    page.goto(fixture.resolve().as_uri())
    return page
