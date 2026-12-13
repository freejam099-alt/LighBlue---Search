"""Regression tests for the 'web_search returns 0 results' fixes."""
from types import SimpleNamespace as N

import pytest

from open_search_batalion.core.search.core.multi_engines import MultiSearchResult
from open_search_batalion.tools import multi_search as ms
from open_search_batalion.utils.markdown_formatter import format_multi_search_markdown
from open_search_batalion.utils.query import filter_relevant


def R(t, d="", u="https://x.test/a", e="Bing", pos=1):
    return MultiSearchResult(title=t, url=u, description=d, engine=e, position=pos, timestamp="t")


def test_relevance_filter_keeps_short_brand_words():
    q = "Meta AI official logo PNG download"  # old filter only looked at 'official' and 'download'
    kept, _ = filter_relevant([R("Meta Brand Resources", "logo assets", "https://about.meta.com"), R("Weather", "rain")], q)
    assert [r.title for r in kept] == ["Meta Brand Resources"]
    assert filter_relevant([R("某某 公司", "这是中文内容")], q)[0] == []


class FakeEngine:
    def __init__(self, name, by_query):
        self.name, self.by_query, self.last_status, self.visited_urls = name, by_query, "", set()
        self.queries = []

    async def search(self, query, num_results=10, extract_content=True, follow_links=True, max_depth=2):
        self.queries.append(query)
        self.last_status = "HTTP 200"
        return self.by_query.get(query, [])

    async def close(self): pass


@pytest.mark.asyncio
async def test_retry_with_simplified_query_and_status():
    q = "best open source MCP server for web search locally"
    simple = "open source MCP server web search locally"  # "best"/"for" are stop words
    eng = {"bing": FakeEngine("Bing", {simple: [R("MCP server", "web search", "https://gh.test/mcp")]}),
           "yahoo": FakeEngine("Yahoo", {})}
    orch = ms.MultiSearchOrchestrator(); orch.engines = eng
    out = await orch.search_all_engines(q, num_results=5, extract_content=False)
    assert out["summary"]["retried_query"] == simple and out["summary"]["total_results"] == 1
    assert eng["bing"].queries == [q, simple]
    md = format_multi_search_markdown(out)
    assert "1 unique (from 1/2 engines)" in md and "Yahoo" in md and "disederhanakan" in md


@pytest.mark.asyncio
async def test_zero_results_shows_reasons_and_is_not_cached(monkeypatch):
    eng = {"bing": FakeEngine("Bing", {})}
    eng["bing"].search = None  # replaced below
    state = {"n": 0}

    async def search(query, num_results=10, extract_content=True, follow_links=True, max_depth=2):
        state["n"] += 1
        eng["bing"].last_status = "gagal: HTTP 403"
        return [] if state["n"] <= 1 else [R("Meta logo", "official", "https://about.meta.com/b")]

    eng["bing"].search = search
    orch = ms.MultiSearchOrchestrator(); orch.engines = eng
    monkeypatch.setattr(ms, "_orchestrator", orch)

    class Ctx:
        async def info(self, *a, **k): pass
        async def error(self, *a, **k): pass
        async def report_progress(self, *a, **k): pass

    import uuid
    q = f"cache-test meta logo {uuid.uuid4().hex}"  # unique: the file cache survives between test runs
    first = await ms.web_search(q, Ctx(), num_results=3, extract_content=False)
    assert "Tidak ada hasil" in first and "HTTP 403" in first
    second = await ms.web_search(q, Ctx(), num_results=3, extract_content=False)  # must NOT come from cache
    assert "Meta logo" in second


@pytest.mark.asyncio
async def test_ddg_lite_fallback_parses_table(monkeypatch):
    from open_search_batalion.core.search.engines.duckduckgo import duckduckgo_engine as d
    from open_search_batalion.utils.serp import SerpPage

    lite = ("<table><tr><td><a rel='nofollow' href='//duckduckgo.com/l/?uddg=https%3A%2F%2Fgithub.com%2Fx%2Fmcp' class='result-link'>x/mcp</a></td></tr>"
            "<tr><td class='result-snippet'>An MCP server</td></tr></table>")

    async def fake_serp(url, params=None, headers=None, timeout=5.0):
        if "lite." in url:
            return SerpPage(200, lite), None
        return None, "HTTP 202"

    monkeypatch.setattr(d, "serp_get", fake_serp)
    res = await d.DuckDuckGoSearchEngine()._search_html("mcp server", 5)
    assert res and res[0].url == "https://github.com/x/mcp" and res[0].description == "An MCP server"


@pytest.mark.asyncio
async def test_serp_get_falls_back_to_httpx_when_scrapling_breaks(monkeypatch):
    import httpx
    from open_search_batalion.utils import serp

    class Boom:
        @staticmethod
        async def get(*a, **k): raise RuntimeError("curl_cffi not supported on this platform")

    import scrapling.fetchers as sf
    monkeypatch.setattr(sf, "AsyncFetcher", Boom)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text="<html><li class='b_algo'>ok</li></html>"))
    real = httpx.AsyncClient
    monkeypatch.setattr(serp.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw))
    page, err = await serp.serp_get("https://www.bing.com/search", params={"q": "a b"}, timeout=5)
    assert err is None and page.status == 200 and len(page.css("li.b_algo")) == 1
