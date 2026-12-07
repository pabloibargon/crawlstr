import pytest

from crawlstr.browser.aria import AriaSnapshot
from crawlstr.browser.render import render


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
    view = render(snapshot)
    assert 'button "Open" [ref=1]' in view
    assert 'button "Open" [ref=2]' in view
    assert 'link "Details" [ref=3]' in view
    assert 'button "Unavailable" [disabled]' in view
    assert "[ref=4]" not in view
