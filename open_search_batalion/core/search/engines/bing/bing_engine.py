"""Bing web search -- rewritten.

Problems fixed vs. the old engine:
  * It pinned mkt=en-US, so Indonesian (or any non-English) queries returned unrelated English results.
    The market/language now follows the query (utils.lang) or the `region` argument.
  * Result links were Bing tracking redirects (bing.com/ck/a?...u=a1<base64>); they are now decoded.
  * It depended on one HTML layout. Now: RSS feed (format=rss: direct links, tiny, fast) with the HTML
    page as a hedged fallback (started after 1.2 s or when RSS fails), plus layout-agnostic parsing.
"""
import html as _html
import re
from typing import Dict, List

from lxml import etree

from open_search_batalion.logging.logger import logger
from open_search_batalion.utils.lang import get_ctx
from open_search_batalion.utils.query import filter_relevant
from open_search_batalion.utils.serp import detect_block, hedged, html_of, serp_get
from open_search_batalion.utils.serp_parse import extract_heading_results
from open_search_batalion.utils.serp_urls import unwrap_url

from ...core.multi_engines import SERP_TIMEOUT, MultiSearchResult, SerpEngine

_FRESH = {"day": 'ex1:"ez1"', "week": 'ex1:"ez2"', "month": 'ex1:"ez3"'}
_TAG = re.compile(r"<[^>]+>")


class BingSearchEngine(SerpEngine):
    def __init__(self):
        super().__init__("Bing", "https://www.bing.com")
        self.search_url = f"{self.base_url}/search"

    def _params(self, query: str, n: int) -> Dict:
        ctx = get_ctx(query)
        loc = ctx.locale
        p = {"q": query, "mkt": loc.mkt, "setlang": loc.setlang, "cc": loc.country.upper(), "count": min(max(n, 10), 50)}
        if ctx.time_range in _FRESH:
            p["filters"] = _FRESH[ctx.time_range]
        return p

    async def _search_html(self, query: str, num_results: int) -> List[MultiSearchResult]:
        loc = get_ctx(query).locale
        params, headers = self._params(query, num_results), {"Accept-Language": loc.accept}
        reasons: List[str] = []

        async def rss():
            page, err = await serp_get(self.search_url, params={**params, "format": "rss"}, headers=headers, timeout=SERP_TIMEOUT)
            if page is None:
                reasons.append(f"rss {err}"); return []
            res = self.parse_rss(page.body if hasattr(page, "body") else b"", num_results)
            if not res:
                reasons.append("rss 0 item")
            return res

        async def web():
            page, err = await serp_get(self.search_url, params=params, headers=headers, timeout=SERP_TIMEOUT)
            if page is None:
                reasons.append(f"html {err}"); return []
            html = html_of(page)
            res = self.parse_html(page, num_results)
            if not res:
                reasons.append(f"html 0 kartu ({len(html)} byte; {detect_block(html) or 'layout tidak dikenali'})")
            return res

        results = await hedged([rss, web], delay=1.2)
        results, relaxed = filter_relevant(results, query)
        self.last_status = f"{len(results)} hasil ({loc.mkt})" if results else "; ".join(reasons) or "0 hasil"
        return results

    # ---- parsers (also used by tests)
    def parse_rss(self, body: bytes, n: int) -> List[MultiSearchResult]:
        out: List[MultiSearchResult] = []
        try:
            root = etree.fromstring(body, parser=etree.XMLParser(resolve_entities=False, no_network=True, recover=True))
        except Exception as e:
            logger.debug("Bing RSS parse failed: %s", e)
            return out
        if root is None:
            return out
        for item in root.iter("item"):
            title = self._clean_text(_html.unescape(item.findtext("title") or ""))
            url = unwrap_url((item.findtext("link") or "").strip())
            desc = self._clean_text(_html.unescape(_TAG.sub("", item.findtext("description") or "")))
            if title and url.startswith("http"):
                out.append(self._mk(title, url, desc, len(out) + 1))
            if len(out) >= n:
                break
        return out

    def parse_html(self, page, n: int) -> List[MultiSearchResult]:
        out: List[MultiSearchResult] = []
        cards = page.css("li.b_algo") or page.css("#b_results > li:not(.b_ad):not(.b_ans)")
        for card in cards:
            links = card.css("h2 a")
            if not links:
                continue
            title = self._clean_text(links[0].get_all_text() or "")
            url = unwrap_url(links[0].attrib.get("href", ""))
            if not title or not url.startswith("http") or "bing.com/search" in url:
                continue
            snip = card.css("div.b_caption p, p.b_lineclamp2, p.b_lineclamp3, p.b_paractl, .b_snippet, .b_algoSlug")
            out.append(self._mk(title, url, self._clean_text(snip[0].get_all_text() or "") if snip else "", len(out) + 1))
            if len(out) >= n:
                return out
        if not out:  # layout changed: generic heading+anchor extraction
            for r in extract_heading_results(page, n):
                if "bing.com" not in r["url"]:
                    out.append(self._mk(r["title"], r["url"], r["snippet"], len(out) + 1))
        return out
