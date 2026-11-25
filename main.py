import json
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

import instructor
import yaml
from litellm import completion
from playwright.sync_api import Locator, Page, TimeoutError, sync_playwright
from pydantic import BaseModel, Field

from aria_tree import view

ActionVerb = Literal["click", "inspect"]


class AgentBrowserException(Exception):
    context: str

    def __init__(self, context: str, *args):
        self.context = context
        super().__init__(*args)


class ElementNotClickable(AgentBrowserException):

    def __init__(self):
        super().__init__(
            "The element you tried to click is not clickable try a link or button"
        )


class Action(BaseModel):
    verb: ActionVerb
    reference: int


class FinishStatus(BaseModel):
    verb: Literal["finish"]
    status: Literal["success", "not found", "failed"]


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
                return self.view
            case "click":
                try:
                    self._references[action.reference].click()
                except TimeoutError:
                    raise ElementNotClickable()
                return "Clicked"

    @property
    def tool_descriptions(self):
        return """You will see a simplified view of the web page (aria snapshot)
        You can interact with the elements there by the reference number annotated like
        [ref n].

        The view will be truncated, to obtain more detail for an element use the 'inspect'
        action.

        You can click elements, but make sure you click clickable ones like links or buttons.
        """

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
        context = browser.view
        messages = [
            {
                "role": "developer",
                "content": "You are navigating a webpage. Your goal is to remove the cookie banner"
                f" by accepting cookies. {AgentBrowser.tool_descriptions}"
                "Use the exit tool when you are finished.",
            },
            {"role": "user", "content": context},
        ]
        while True:
            print(context)
            result = client.create(
                response_model=Annotated[
                    Action | FinishStatus, Field(discriminator="verb")
                ],
                messages=messages,
                **config["llm"],
            )
            print(result)
            if isinstance(result, FinishStatus):
                break
            try:
                context = browser.act(result)
            except AgentBrowserException as e:
                context = e.context

            messages.append(
                {
                    "role": "assistant",
                    "content": json.dumps(result.model_dump_json(indent=2)),
                }
            )
            messages.append({"role": "tool", "content": context})


if __name__ == "__main__":
    main()
