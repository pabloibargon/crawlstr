from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, NewType

import instructor
import yaml
from litellm import completion
from playwright.sync_api import Locator, Page, sync_playwright
from pydantic import BaseModel, ConfigDict

from aria_tree import view

ActionVerb = Literal["click", "inspect"]


class Action(BaseModel):
    verb: ActionVerb
    reference: int


class AgentBrowser:

    def __init__(self, page: Page):
        self.page = page
        self._references: dict[int, Locator] = {}
        self._current_loc = self.page.locator("body")
        self.update_view()

    def update_view(self):
        self.view, self._references = view(self._current_loc)

    def act(self, action: Action):
        match action.verb:
            case "inspect":
                self._current_loc = self._references[action.reference]
                self.update_view()
            case "click":
                self._references[action.reference].click()
                self.update_view()

    @property
    def tool_descriptions(self):
        return ""

    @classmethod
    @contextmanager
    def open(cls, url: str) -> Generator["AgentBrowser"]:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(
                url,
                wait_until="domcontentloaded",
            )
            yield cls(page)
            browser.close()


def main() -> None:
    config_path = Path(__file__).with_name("config.yml")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    client = instructor.from_litellm(completion, mode=instructor.Mode.JSON_SCHEMA)

    url = "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/calls-for-proposals"
    with AgentBrowser.open(url) as browser:
        while True:
            result = client.create(
                **config["llm"],
                response_model=Action,
                messages=[
                    {
                        "role": "system",
                        "content": f"You are navigating a webpage. Your goal is to accept cookies. {AgentBrowser.tool_descriptions}",
                    },
                    {"role": "user", "content": browser.view},
                ],
            )
            print(result.model_dump_json(indent=2))
            browser.act(result)


if __name__ == "__main__":
    main()
