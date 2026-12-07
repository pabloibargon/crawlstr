from crawlstr.browser.aria import AriaSnapshot
from crawlstr.browser.collection import compile_aria_collection


def _show_listing(page, template):
    page.locator(template).evaluate(
        "template => template.ownerDocument.body.append(template.content.cloneNode(true))"
    )


def test_compiled_collection_retrieves_the_group_after_reload(references_page):
    page = references_page
    _show_listing(page, "#collection")
    body = page.locator("body")
    snapshot = AriaSnapshot.read(body)
    a, _, b = next(item.children for item in snapshot.items if item.role == "main")

    collection = compile_aria_collection(body, snapshot, [a, b])

    assert collection is not None
    assert collection.all_text_contents() == ["Grant A", "Grant B"]

    page.reload()
    _show_listing(page, "#collection-next")
    assert collection.all_text_contents() == ["Grant C", "Grant D", "Grant E"]


def test_collection_requires_exact_membership_and_order(references_page):
    page = references_page
    _show_listing(page, "#collection")
    body = page.locator("body")
    snapshot = AriaSnapshot.read(body)
    a, promo, b = next(item.children for item in snapshot.items if item.role == "main")
    (related,) = next(
        item.children for item in snapshot.items if item.role == "complementary"
    )

    assert compile_aria_collection(body, snapshot, [b, a]) is None
    assert compile_aria_collection(body, snapshot, [a, promo]) is None
    assert compile_aria_collection(body, snapshot, [a, related]) is None
