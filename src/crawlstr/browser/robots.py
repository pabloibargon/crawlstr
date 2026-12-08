"""Per-session robots.txt rules for the origins a crawl visits."""

from urllib.parse import urlsplit, urlunsplit

import httpx
from protego import Protego

USER_AGENT = "crawlstr"


class Robots:
    def __init__(self, timeout: float):
        self._timeout = timeout
        self._policies: dict[str, Protego | str] = {}

    def denial_reason(self, url: str) -> str | None:
        scheme, authority, path, _, _ = urlsplit(url)
        if scheme not in {"http", "https"} or path == "/robots.txt":
            return None

        robots_url = urlunsplit((scheme, authority, "/robots.txt", "", ""))
        if robots_url not in self._policies:
            self._policies[robots_url] = self._fetch(robots_url)
        policy = self._policies[robots_url]
        if isinstance(policy, str):
            return policy
        if not policy.can_fetch(url, USER_AGENT):
            return f"robots.txt disallows {url}"
        return None

    def _fetch(self, url: str) -> Protego | str:
        try:
            with httpx.Client(
                headers={"User-Agent": USER_AGENT},
                timeout=self._timeout,
                follow_redirects=True,
                max_redirects=5,
            ) as client:
                response = client.get(url)
                if response.status_code in {404, 410}:
                    return Protego.parse("")
                response.raise_for_status()
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            return f"Could not check {url}: {exc}"
        return Protego.parse(response.content.decode("utf-8-sig", errors="replace"))
