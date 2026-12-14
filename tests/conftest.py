from collections.abc import Iterator
from dataclasses import replace
from os import getenv
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Error, sync_playwright

from crawlstr.ai.decision import DecisionClient
from crawlstr.config import Config


@pytest.fixture(scope="session")
def app_config() -> Config:
    return Config.from_mapping(
        {
            "llm": {
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "d1:2b",
                "timeout": 300,
            },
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
    model = getenv("CRAWLSTR_TEST_MODEL")
    if not model:
        # Some local servers load d1:2b with only 4096 tokens. The full
        # pagination view can exceed that window.
        try:
            tags = httpx.get("http://127.0.0.1:11434/api/tags", timeout=5)
        except httpx.ConnectError as exc:
            pytest.skip(f"Decision server unavailable: {exc}")
        if tags.is_success and any(
            m["name"] == "crawlstr-d1:16k" for m in tags.json()["models"]
        ):
            model = "crawlstr-d1:16k"
    settings = replace(app_config.model, model=model or app_config.model.model)
    with DecisionClient.open(settings) as client:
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
        try:
            browser = playwright.chromium.launch()
        except Error as exc:
            if "Executable doesn't exist" in str(exc) or "missing dependencies" in str(
                exc
            ):
                pytest.skip(f"Chromium unavailable: {exc}")
            raise
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    with browser.new_context() as context:
        yield context.new_page()


@pytest.fixture
def references_page(page):
    fixture = Path(__file__).parent / "fixtures" / "references.html"
    page.goto(fixture.resolve().as_uri())
    return page
