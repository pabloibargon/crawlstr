"""Serve real catalogue and detail pages to the production browser on loopback."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from crawlstr.browser import AgentBrowser
from crawlstr.browser.aria import AriaSnapshot
from crawlstr.browser.robots import Robots
from crawlstr.records.pages import DocumentReference, detail_url, extract_detail


@pytest.fixture(scope="module")
def portal():
    directory = Path(__file__).parent / "fixtures/portal"
    handler = partial(SimpleHTTPRequestHandler, directory=str(directory))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def test_robots_applies_most_specific_rule_to_the_request_path(portal):
    policy = Robots(5)
    assert policy.denial_reason(portal + "/private/draft.html?lang=ca")
    assert policy.denial_reason(portal + "/private/public/forms.pdf") is None
    assert policy.denial_reason(portal + "/innovacio.html") is None


def test_detail_resolves_sections_and_document_links_without_leaving_listing(
    portal, page, app_config
):
    page.goto(portal + "/")
    browser = AgentBrowser(page, app_config)
    active, blocked = [
        AriaSnapshot.read(article).items
        for article in page.get_by_role("article").all()
    ]
    assert detail_url(active, page.url) == portal + "/innovacio.html"
    assert extract_detail(blocked, browser=browser) is None
    assert browser.fetch_document(portal + "/private/draft.html") is None
    detail = extract_detail(active, browser=browser)
    assert detail is not None
    assert page.url == portal + "/"
    assert page.context.pages == [page]
    assert detail.title == "Innovació industrial | Ajuts"
    assert [(s.level, s.anchor) for s in detail.sections] == [
        (1, None),
        (2, "requisits"),
        (3, "costos"),
        (2, "sollicitud"),
    ]
    assert (
        detail.sections[1].text
        == "Les pimes amb establiment operatiu a Catalunya.\nBases reguladores"
    )
    assert detail.sections[2].text == "Concepte | Import màxim\nEquipament | 30.000 €"
    assert detail.documents == [
        DocumentReference(
            portal + "/documents/bases.PDF?any=2027", "Bases reguladores", "pdf", (1, 3)
        ),
        DocumentReference(
            portal + "/documents/download?doc=4", "Memòria tècnica", "docx", (3,)
        ),
    ]
