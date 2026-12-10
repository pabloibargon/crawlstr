from collections.abc import Iterator
from dataclasses import dataclass, replace
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup, CData, NavigableString, Tag

from ..browser.aria import AriaItem
from ..browser.session import AgentBrowser

_HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
_LINE_BREAKS = {
    "address",
    "blockquote",
    "br",
    "dd",
    "div",
    "dt",
    "li",
    "p",
    "pre",
    "section",
    "tr",
}
_DOCUMENT_FORMATS = ("pdf", "docx")
_DOCUMENT_TYPES = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
}


@dataclass(frozen=True)
class DetailSection:
    heading: str | None
    level: int | None
    anchor: str | None
    text: str


@dataclass(frozen=True)
class DocumentReference:
    url: str
    label: str
    format: str
    section_ordinals: tuple[int, ...] = ()


@dataclass(frozen=True)
class DetailPage:
    url: str
    title: str | None
    sections: list[DetailSection]
    documents: list[DocumentReference]


def _http_url(value: str, base_url: str) -> str | None:
    if not value:
        return None
    try:
        url = urljoin(base_url, value)
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme in {"http", "https"} and parts.hostname else None


def _result_urls(items: list[AriaItem]) -> Iterator[str]:
    for item in items:
        if item.role == "/url" and item.value:
            yield item.value.strip()
        yield from _result_urls(item.children)


def detail_url(row: list[AriaItem], base_url: str) -> str | None:
    url = next(_result_urls(row), "")
    return _http_url(url, base_url)


def _attribute(tag: Tag, name: str) -> str:
    value = tag.get(name)
    return value.strip() if isinstance(value, str) else ""


def _content_parts(element: Tag) -> Iterator[Tag | str]:
    if element.name == "aside":
        return
    if element.name in _HEADINGS:
        yield element
        return

    separator = "\n" if element.name in _LINE_BREAKS else ""
    if separator:
        yield separator
    for child in element.children:
        if isinstance(child, Tag):
            yield from _content_parts(child)
        elif isinstance(child, NavigableString) and type(child) in (
            NavigableString,
            CData,
        ):
            yield str(child).replace("\n", " ")
    if element.name in {"td", "th"} and isinstance(element.find_next_sibling(), Tag):
        yield " | "
    elif separator:
        yield separator


def _sections(content: Tag) -> Iterator[tuple[Tag | None, DetailSection]]:
    heading = None
    text_parts: list[str] = []
    for part in _content_parts(content):
        if isinstance(part, Tag):
            if section := _section(heading, text_parts):
                yield heading, section
            heading, text_parts = part, []
        else:
            text_parts.append(part)
    if section := _section(heading, text_parts):
        yield heading, section


def _section(heading: Tag | None, parts: list[str]) -> DetailSection | None:
    lines = (" ".join(line.split()) for line in "".join(parts).splitlines())
    text = "\n".join(filter(None, lines))
    if heading is None:
        return DetailSection(None, None, None, text) if text else None
    return DetailSection(
        heading.get_text(" ", strip=True),
        _HEADINGS.index(heading.name) + 1,
        _attribute(heading, "id") or None,
        text,
    )


def _documents(
    body: Tag,
    content: Tag,
    base_url: str,
    heading_ordinals: dict[int, int],
    preamble: int | None,
) -> list[DocumentReference]:
    documents: dict[str, DocumentReference] = {}
    ordinal = preamble
    for link in body.find_all([*_HEADINGS, "a"]):
        if link.name != "a":
            ordinal = heading_ordinals.get(id(link), ordinal)
            continue
        url = _http_url(_attribute(link, "href"), base_url)
        if url is None:
            continue
        section = ordinal if any(parent is content for parent in link.parents) else None
        if reference := documents.get(url):
            if section is not None and section not in reference.section_ordinals:
                documents[url] = replace(
                    reference, section_ordinals=(*reference.section_ordinals, section)
                )
            continue
        media_type = _attribute(link, "type").split(";", 1)[0].strip().lower()
        path = unquote(urlsplit(url).path)
        names = (path.lower(), _attribute(link, "download").lower())
        kind = _DOCUMENT_TYPES.get(media_type) or next(
            (
                kind
                for kind in _DOCUMENT_FORMATS
                if any(name.endswith(f".{kind}") for name in names)
            ),
            None,
        )
        if kind:
            label = link.get_text(" ", strip=True) or _attribute(link, "aria-label")
            sections = (section,) if section is not None else ()
            documents[url] = DocumentReference(url, label, kind, sections)
    return list(documents.values())


def extract_detail(row: list[AriaItem], *, browser: AgentBrowser) -> DetailPage | None:
    """Extract detail from the first URL in an emitted crawler row."""
    url = detail_url(row, browser.page.url)
    if url is None:
        return None
    fetched = browser.fetch_html(url)
    if fetched is None:
        return None

    page_url, html = fetched
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else None
    base = soup.select_one("base[href]")
    base_url = _http_url(_attribute(base, "href"), page_url) if base else None

    body = soup.body or soup
    for element in reversed(
        body.select(
            "head, nav, [role=navigation], footer, script, style, template, noscript, [hidden]"
        )
    ):
        element.decompose()
    content = body.select_one("main, [role=main]") or body.select_one("article") or body
    groups = list(_sections(content))
    sections = [section for _, section in groups]
    heading_ordinals = {
        id(heading): ordinal
        for ordinal, (heading, _) in enumerate(groups)
        if heading is not None
    }
    preamble = 0 if groups and groups[0][0] is None else None
    documents = _documents(
        body, content, base_url or page_url, heading_ordinals, preamble
    )
    if not title:
        title = next(
            (section.heading for section in sections if section.level == 1), None
        )
    return DetailPage(page_url, title, sections, documents)
