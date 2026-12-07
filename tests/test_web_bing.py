"""Bing RSS is a web-search fallback, parsed without a network call."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from jaeger_agent.tools import web, web_bing

FEED = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>q - Bing</title>
<item><title>First &amp; best</title><link>https://a.example/1</link>
<description>A &lt;b&gt;bold&lt;/b&gt; claim</description></item>
<item><title>No link</title><link></link><description>x</description></item>
<item><title>Script</title><link>javascript:alert(1)</link></item>
<item><title>Second</title><link>https://b.example/2</link></item>
<item><title>Third</title><link>https://c.example/3</link></item>
</channel></rss>"""


def _stub_requests(monkeypatch, text):
    seen = {}

    def get(url, **kwargs):
        seen.update(url=url, **kwargs)
        return SimpleNamespace(text=text, raise_for_status=lambda: None)

    monkeypatch.setitem(sys.modules, "requests", SimpleNamespace(get=get))
    return seen


def test_parse_keeps_real_links_cleans_markup_and_limits():
    assert web_bing.parse_bing_rss(FEED, 2) == [
        {"title": "First & best", "url": "https://a.example/1",
         "snippet": "A bold claim"},
        {"title": "Second", "url": "https://b.example/2", "snippet": None},
    ]
    assert web_bing.parse_bing_rss("<html>captcha", 5) == []


def test_search_requests_the_rss_feed(monkeypatch):
    seen = _stub_requests(monkeypatch, FEED)
    assert len(web_bing.search_bing_rss("jaeger", 5)) == 3
    assert seen["url"] == "https://www.bing.com/search"
    assert seen["params"] == {"format": "rss", "q": "jaeger"}


def test_empty_feed_raises_so_the_chain_advances(monkeypatch):
    _stub_requests(monkeypatch, "<rss><channel/></rss>")
    with pytest.raises(RuntimeError):
        web_bing.search_bing_rss("jaeger", 5)


def test_chain_falls_back_to_bing_before_wikipedia(monkeypatch):
    names = [name for name, _ in web._BACKENDS]
    assert names.index("ddg_html") < names.index("bing_rss") < names.index("wikipedia_api")

    def down(query, max_results):
        raise RuntimeError("down")

    _stub_requests(monkeypatch, FEED)
    monkeypatch.setattr(web, "_BACKENDS", [
        (name, fn if name == "bing_rss" else down) for name, fn in web._BACKENDS])
    result = web.web_search("jaeger", max_results=1)
    assert result["backend"] == "bing_rss"
    assert result["results"][0]["url"] == "https://a.example/1"
    assert len(result["tried"]) == names.index("bing_rss")
