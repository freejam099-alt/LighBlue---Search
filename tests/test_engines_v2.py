"""Engine rewrite: parsers (fixtures), locale, Google strategies, orchestrator wait logic, hedging."""
import asyncio
import base64
import time

import pytest

from open_search_batalion.core.search.engines.bing.bing_engine import BingSearchEngine
from open_search_batalion.core.search.engines.duckduckgo import duckduckgo_engine as ddg
from open_search_batalion.core.search.engines.google import google_engine as ge
from open_search_batalion.core.search.engines.wikipedia import wikipedia_engine as we
from open_search_batalion.core.search.engines.yahoo.yahoo_engine import YahooSearchEngine
from open_search_batalion.tools import multi_search as ms
from open_search_batalion.utils.lang import detect_lang, resolve, set_ctx
from open_search_batalion.utils.serp import SerpPage, detect_block, hedged
from open_search_batalion.utils.serp_parse import extract_heading_results
from open_search_batalion.utils.serp_urls import unwrap_url


def b64u(s):
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


# ------------------------------------------------------------------ locale
@pytest.mark.parametrize("q,lang", [("inflasi Aceh 2026 Bank Indonesia Banda Aceh", "id"), ("cara membuat nasi goreng", "id"),
                                    ("Meta AI official logo PNG download", "en"),
                                    ("best open source MCP server for web search locally", "en"),
                                    ("what is the best way to learn rust", "en"), ("Москва погода", "ru")])
def test_detect_lang(q, lang):
    assert detect_lang(q) == lang


def test_bing_params_follow_query_language_not_forced_english():
    q = "inflasi Aceh 2026 Bank Indonesia"
    set_ctx(q, "auto", "week")
    p = BingSearchEngine()._params(q, 10)
    assert p["mkt"] == "id-ID" and p["setlang"] == "id" and p["cc"] == "ID" and p["filters"] == 'ex1:"ez2"'
    set_ctx("rust tutorial", "gb")
    assert BingSearchEngine()._params("rust tutorial", 10)["mkt"] == "en-GB"


# ------------------------------------------------------------------ URL unwrapping
def test_unwrap_redirects():
    assert unwrap_url("https://www.bing.com/ck/a?!&&p=1&u=a1" + b64u("https://bps.go.id/a?b=1") + "&ntb=1") == "https://bps.go.id/a?b=1"
    assert unwrap_url("https://r.search.yahoo.com/_ylt=A/RV=2/RE=1/RO=10/RU=https%3a%2f%2fbi.go.id%2fx/RK=2/RS=z-") == "https://bi.go.id/x"
    assert unwrap_url("//duckduckgo.com/l/?uddg=https%3A%2F%2Fgithub.com%2Fa&rut=1") == "https://github.com/a"
    assert unwrap_url("/url?q=https://a.b/c&sa=U&ved=1") == "https://a.b/c"
    assert unwrap_url("https://example.com/plain") == "https://example.com/plain"


# ------------------------------------------------------------------ Bing
def test_bing_rss_and_html_fixtures():
    rss = ("<?xml version='1.0'?><rss><channel>"
           "<item><title>Inflasi Aceh &amp; BI</title><link>https://aceh.bps.go.id/inflasi</link><description>Data &lt;b&gt;inflasi&lt;/b&gt; Aceh</description></item>"
           "<item><title>Dua</title><link>https://www.bing.com/ck/a?u=a1" + b64u("https://bi.go.id/d") + "</link><description>x</description></item></channel></rss>")
    r = BingSearchEngine().parse_rss(rss.encode(), 5)
    assert [x.url for x in r] == ["https://aceh.bps.go.id/inflasi", "https://bi.go.id/d"]
    assert r[0].title == "Inflasi Aceh & BI" and r[0].description == "Data inflasi Aceh"
    html = ('<ol id="b_results"><li class="b_ad"><h2><a href="https://ad.test">AD</a></h2></li>'
            '<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?!&u=a1' + b64u("https://bi.go.id/x") + '">BI <b>Aceh</b></a></h2>'
            '<div class="b_caption"><p>Laporan inflasi</p></div></li></ol>')
    h = BingSearchEngine().parse_html(SerpPage(200, html), 5)
    assert len(h) == 1 and h[0].url == "https://bi.go.id/x" and h[0].title == "BI Aceh" and h[0].description == "Laporan inflasi"


def test_bing_html_unknown_layout_falls_back_to_heading_extractor():
    html = '<div><div class="zz"><a href="https://a.test/p"><h3>Judul A</h3></a><div><span>Ini adalah deskripsi panjang tentang halaman A yang cukup.</span></div></div></div>'
    h = BingSearchEngine().parse_html(SerpPage(200, html), 5)
    assert h and h[0].url == "https://a.test/p"


# ------------------------------------------------------------------ DDG / Yahoo
def test_ddg_html_fixture_keeps_bold_text():
    html = ('<div class="result results_links"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fgithub.com%2Fx%2Fmcp&rut=1">x/<b>mcp</b></a>'
            '<a class="result__snippet">An <b>MCP</b> server for search</a></div>'
            '<div class="result result--ad"><a class="result__a" href="https://ad.test">ad</a></div>')
    r = ddg.DuckDuckGoSearchEngine().parse_html(SerpPage(200, html), 5)
    assert len(r) == 1 and r[0].url == "https://github.com/x/mcp" and r[0].description == "An MCP server for search"


def test_yahoo_fixture_decodes_redirect():
    html = ('<div class="algo-sr"><div class="compTitle"><h3 class="title"><a href="https://r.search.yahoo.com/_ylt=A/RV=2/RE=1/RO=10/RU=https%3a%2f%2fbps.go.id%2fx/RK=2/RS=z-">BPS <span>Aceh</span></a></h3></div>'
            '<div class="compText"><p>Statistik</p></div></div>')
    r = YahooSearchEngine().parse(SerpPage(200, html), 5)
    assert r and r[0].url == "https://bps.go.id/x" and r[0].title == "BPS Aceh"


# ------------------------------------------------------------------ Google parsing (3 layouts)
CLASSIC = ('<div id="search"><div class="g"><div class="yuRUbf"><a href="/url?q=https://about.meta.com/brand/&sa=U"><h3>Meta Brand Resources</h3>'
           '<div><span>about.meta.com › brand</span></div></a></div><div class="VwiC3b"><span>Download the official Meta logo and brand assets for use in your projects.</span></div></div>'
           '<div class="g"><a href="https://www.google.com/search?q=related"><h3>Related searches</h3></a></div>'
           '<div class="g"><a href="https://github.com/x/mcp"><h3>x/mcp: MCP server</h3></a><div><span>A local MCP server that searches the web without API keys at all.</span></div></div></div>')
ROLE = '<main><div><div><a href="https://id.wikipedia.org/wiki/Inflasi"><div role="heading" aria-level="3">Inflasi - Wikipedia</div></a><div>Inflasi adalah kenaikan harga barang dan jasa secara umum dan terus-menerus.</div></div></div></main>'
UNKNOWN = '<section><div class="q1"><a class="z9" href="https://bi.go.id/aceh"><span><h3 class="a1">Bank Indonesia Aceh</h3></span></a><p class="k">Perwakilan Bank Indonesia Provinsi Aceh melaporkan perkembangan inflasi bulanan.</p></div></section>'


@pytest.mark.parametrize("html,url,title", [(CLASSIC, "https://about.meta.com/brand/", "Meta Brand Resources"),
                                            (ROLE, "https://id.wikipedia.org/wiki/Inflasi", "Inflasi - Wikipedia"),
                                            (UNKNOWN, "https://bi.go.id/aceh", "Bank Indonesia Aceh")])
def test_google_parser_handles_layouts(html, url, title):
    r = extract_heading_results(SerpPage(200, html))
    assert r and r[0]["url"] == url and r[0]["title"] == title
    assert len(r[0]["snippet"]) > 30


def test_google_parser_skips_google_internal_and_dedupes():
    r = extract_heading_results(SerpPage(200, CLASSIC))
    assert [x["url"] for x in r] == ["https://about.meta.com/brand/", "https://github.com/x/mcp"]


def test_block_detection():
    assert "diblokir" in detect_block("<html>Our systems have detected unusual traffic</html>")
    assert "JavaScript" in detect_block("<noscript><meta content=\"0;url=/httpservice/retry/enablejs\"></noscript>")
    assert detect_block(CLASSIC) is None


# ------------------------------------------------------------------ Google strategies
@pytest.mark.asyncio
async def test_google_html_paginates_and_sets_locale(monkeypatch):
    seen = []

    async def fake(url, params=None, headers=None, timeout=5.0, method="GET", data=None):
        seen.append(params)
        return SerpPage(200, CLASSIC.replace("github.com/x/mcp", f"github.com/x/mcp{params['start']}")), None

    monkeypatch.setattr(ge, "serp_get", fake)
    set_ctx("inflasi Aceh 2026 Bank Indonesia", "auto", "month")
    res = await ge.GoogleSearchEngine()._search_html("inflasi Aceh 2026 Bank Indonesia", 25)
    assert sorted(p["start"] for p in seen) == [0, 10, 20]                       # 3 concurrent pages
    assert all(p["hl"] == "id" and p["gl"] == "id" and p["lr"] == "lang_id" and p["tbs"] == "qdr:m" and p["udm"] == 14 for p in seen)
    assert len(res) == len({r.url for r in res}) >= 4


@pytest.mark.asyncio
async def test_google_reports_block_reason_and_stops(monkeypatch):
    calls = []

    async def fake(url, params=None, headers=None, timeout=5.0, method="GET", data=None):
        calls.append(params)
        return SerpPage(200, "<html>Our systems have detected unusual traffic from your computer network</html>"), None

    monkeypatch.setattr(ge, "serp_get", fake)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    eng = ge.GoogleSearchEngine()
    set_ctx("x y", "auto")
    assert await eng._search_html("x y", 5) == []
    assert "diblokir" in eng.last_status and "GOOGLE_API_KEY" in eng.last_status
    assert len(calls) == 1                                                        # did not hammer a block page


@pytest.mark.asyncio
async def test_google_official_api_preferred(monkeypatch):
    got = {}

    async def fake_json(url, params=None, headers=None, timeout=5.0):
        got["p"] = params
        return {"items": [{"title": "Meta Brand", "link": "https://about.meta.com/brand", "snippet": "logo assets"}]}, None

    async def boom(*a, **k):
        raise AssertionError("HTML must not be used when the API answered")

    monkeypatch.setattr(ge, "get_json", fake_json)
    monkeypatch.setattr(ge, "serp_get", boom)
    monkeypatch.setenv("GOOGLE_API_KEY", "k"); monkeypatch.setenv("GOOGLE_CSE_ID", "cx")
    set_ctx("meta ai logo", "auto", "day")
    eng = ge.GoogleSearchEngine()
    res = await eng._search_html("meta ai logo", 5)
    assert res[0].url == "https://about.meta.com/brand" and "API" in eng.last_status
    assert got["p"]["cx"] == "cx" and got["p"]["dateRestrict"] == "d1" and got["p"]["gl"] == "us"


# ------------------------------------------------------------------ Wikipedia
@pytest.mark.asyncio
async def test_wikipedia_uses_language_wiki_and_descriptive_user_agent(monkeypatch):
    calls = []

    async def fake_json(url, params=None, headers=None, timeout=5.0):
        calls.append((url, headers))
        if params.get("list") == "search":
            return {"query": {"search": [{"title": "Inflasi", "pageid": 7, "snippet": "x"}]}}, None
        return {"query": {"pages": {"7": {"extract": "Inflasi adalah kenaikan harga."}}}}, None

    monkeypatch.setattr(we, "get_json", fake_json)
    q = "inflasi di Indonesia"
    set_ctx(q, "auto")
    res = await we.WikipediaSearchEngine().search(q, 3)
    assert calls[0][0].startswith("https://id.wikipedia.org") and len(calls) == 2           # search + ONE batched extract
    assert "OpenSearchBatalion" in calls[0][1]["User-Agent"]
    assert res[0].url == "https://id.wikipedia.org/wiki/Inflasi" and res[0].description.startswith("Inflasi adalah")


# ------------------------------------------------------------------ hedging + orchestrator wait logic
@pytest.mark.asyncio
async def test_hedged_starts_fallback_when_primary_is_slow_or_empty():
    async def slow(): await asyncio.sleep(3); return ["slow"]
    async def fast(): return ["fast"]
    async def empty(): return []
    t = time.perf_counter()
    assert await hedged([slow, fast], delay=0.2) == ["fast"] and time.perf_counter() - t < 1
    assert await hedged([empty, fast], delay=5) == ["fast"]                   # empty primary -> fallback immediately
    assert await hedged([empty, empty], delay=0.1) == []


class FakeEngine:
    def __init__(self, name, delay, result):
        self.name, self.delay, self.result, self.last_status, self.visited_urls = name, delay, result, "", set()

    async def search(self, query, num_results=10, extract_content=True, follow_links=True, max_depth=2):
        await asyncio.sleep(self.delay)
        self.last_status = "ok" if self.result else "gagal: HTTP 403"
        return self.result


def R(t, u):
    from open_search_batalion.core.search.core.multi_engines import MultiSearchResult
    return MultiSearchResult(title=t, url=u, description="d", engine="X", position=1, timestamp="t")


@pytest.mark.asyncio
async def test_fast_failing_engine_does_not_cancel_slower_healthy_engines():
    """Regression: Mojeek 403 (instant) used to cancel DuckDuckGo/Yahoo as 'terlalu lambat'."""
    orch = ms.MultiSearchOrchestrator()
    orch.engines = {"mojeek": FakeEngine("Mojeek", 0.05, []), "wikipedia": FakeEngine("Wikipedia", 0.05, []),
                    "ddg": FakeEngine("DDG", 1.2, [R("A", "https://a.test")]), "yahoo": FakeEngine("Yahoo", 1.6, [R("B", "https://b.test")])}
    out = await orch.search_all_engines("kata kunci", num_results=5, extract_content=False)
    urls = {r["url"] for r in out["results"]["deduplicated"]["results"]}
    assert urls == {"https://a.test", "https://b.test"}


@pytest.mark.asyncio
async def test_slow_engine_is_cut_after_grace_once_someone_answered(monkeypatch):
    monkeypatch.setattr(ms, "SERP_GRACE", 0.3)
    orch = ms.MultiSearchOrchestrator()
    orch.engines = {"a": FakeEngine("A", 0.05, [R("A", "https://a.test")]), "slow": FakeEngine("Slow", 5, [R("S", "https://s.test")])}
    t = time.perf_counter()
    out = await orch.search_all_engines("x y", num_results=5, extract_content=False)
    assert time.perf_counter() - t < 2 and "slow" in out["summary"]["engine_status"] and "lambat" in out["summary"]["engine_status"]["slow"]


@pytest.mark.asyncio
async def test_patience_when_nobody_has_answered_yet():
    orch = ms.MultiSearchOrchestrator()
    orch.engines = {"slowish": FakeEngine("S", 2.5, [R("S", "https://s.test")])}   # longer than the old 2.5-4.5 s window
    out = await orch.search_all_engines("x y", num_results=5, extract_content=False)
    assert out["summary"]["total_results"] == 1


def test_engine_set_is_google_bing_ddg_yahoo_wikipedia():
    assert set(ms.MultiSearchOrchestrator().engines) == {"google", "bing", "duckduckgo", "yahoo", "wikipedia"}
