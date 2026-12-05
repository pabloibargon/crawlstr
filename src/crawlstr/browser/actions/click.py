from dataclasses import dataclass
from urllib.parse import urldefrag, urlsplit

from playwright.sync_api import Error, Locator, TimeoutError

from ..aria import AriaItem
from ..js import load, read
from .action import ActionException, TransitiveAction

CLICK_ROLES = {
    "button",
    "link",
    "checkbox",
    "radio",
    "menuitem",
    "menuitemcheckbox",
    "menuitemradio",
    "switch",
    "tab",
    "combobox",
    "option",
    "treeitem",
    "textbox",
    "searchbox",
    "slider",
    "spinbutton",
}


@dataclass
class ClickAction(TransitiveAction):
    changes_page = True

    def describe(self) -> tuple[str, str]:
        return f"click_{self.reference}", f"Click {self.aria_item.name}"

    @classmethod
    def is_target_item(cls, aria_item: AriaItem) -> bool:
        return aria_item.role in CLICK_ROLES and "[disabled]" not in aria_item.name

    def _link_destination(self, locator: Locator) -> str | None:
        page = locator.page
        try:
            href = read(page, locator.evaluate, "link_destination")
        except Error:
            return None
        if not href or urlsplit(href).scheme not in {"http", "https"}:
            return None
        if urldefrag(href).url == urldefrag(page.url).url:
            return None
        return href

    def act(self) -> None:
        page = self.session.page
        locator = self.locator
        destination = self._link_destination(locator)
        if destination is not None and not self.session.allows_navigation(destination):
            raise ActionException("The link leads outside the starting site.")
        if destination is not None:
            before = read(page, page.evaluate, "dom_state")
        try:
            locator.click()
        except Error as exc:
            raise ActionException(
                "The element could not be clicked. Try another element."
            ) from exc

        if destination is not None and not self.session.navigation_blocked:
            try:
                page.wait_for_function(
                    load("dom_changed"), arg=before, polling=200
                )
            except TimeoutError:
                if (
                    not self.session.navigation_blocked
                    and read(page, page.evaluate, "dom_state") == before
                ):
                    try:
                        page.goto(destination, wait_until="domcontentloaded")
                    except Error as exc:
                        raise ActionException(
                            "Direct navigation to the link failed."
                        ) from exc
