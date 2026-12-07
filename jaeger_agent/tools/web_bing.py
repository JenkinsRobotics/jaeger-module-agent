"""Bing's RSS search feed as a keyless web-search backend.

``https://www.bing.com/search?format=rss`` answers a query with an RSS
document: no API key, no client library, and it keeps working when the
DuckDuckGo endpoints rate-limit. Used by the chain in :mod:`.web`.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from typing import Any

_TAG_RE = re.compile(r"<[^>]+>")


def _clean(raw: str | None) -> str:
    return " ".join(html.unescape(_TAG_RE.sub(" ", raw or "")).split())


def parse_bing_rss(body: str, max_results: int) -> list[dict[str, Any]]:
    """``[{title, url, snippet}]`` from the feed; empty when it is not RSS."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    results = []
    for item in root.findall("./channel/item"):
        title = _clean(item.findtext("title"))
        url = (item.findtext("link") or "").strip()
        if title and url.startswith(("http://", "https://")):
            results.append({"title": title, "url": url,
                            "snippet": _clean(item.findtext("description")) or None})
        if len(results) >= max_results:
            break
    return results


def search_bing_rss(query: str, max_results: int) -> list[dict[str, Any]]:
    import requests
    try:
        import certifi
        verify: Any = certifi.where()
    except ImportError:
        verify = True
    response = requests.get(
        "https://www.bing.com/search",
        params={"format": "rss", "q": query},
        headers={
            "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/131.0 Safari/537.36"),
            "Accept": "application/rss+xml, application/xml, text/xml;q=0.9",
        },
        timeout=10,
        verify=verify,
    )
    response.raise_for_status()
    results = parse_bing_rss(response.text[:300_000], max_results)
    if not results:
        raise RuntimeError("bing_rss parsed zero results")
    return results
