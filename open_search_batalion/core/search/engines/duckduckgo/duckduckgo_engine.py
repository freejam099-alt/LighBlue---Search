"""DuckDuckGo web search -- rewritten.

  * html.duckduckgo.com/html/ is queried with POST (the form the site itself uses; GET is throttled harder)
    and the Lite page runs as a hedged fallback (started after 1 s or when html fails) -- no more waiting
    for a single slow endpoint.
  * Region (kl) follows the query language; freshness (df) maps from time_range.
  * Titles/snippets use get_all_text() (snippets contain <b> tags; .text truncated them).
"""
from typing import List

from open_search_batalion.utils.lang import get_ctx
from open_search_batalion.utils.serp import detect_block, hedged, html_of, serp_get
from open_search_batalion.utils.serp_urls import unwrap_url

from ...core.multi_engines import SERP_TIMEOUT, MultiSearchResult, SerpEngine

_DF = {"day": "d", "week": "w", "month": "m", "year": "y"}


class DuckDuckGoSearchEngine(SerpEngine):
    def __init__(self):
        super().__init__("DuckDuckGo", "https://html.duckduckgo.com")
        self.search_url = f"{self.base_url}/html/"

    async def _search_html(self, query: str, num_results: int) -> List[MultiSearchResult]:
        ctx = get_ctx(query)
        data = {"q": query, "b": "", "kl": ctx.locale.kl}
        if ctx.time_range in _DF:
            data["df"] = _DF[ctx.time_range]
        reasons: List[str] = []

        async def html_post():
            page, err = await serp_get(self.search_url, method="POST", data=data, headers={"Referer": "https://html.duckduckgo.com/", "Accept-Language": ctx.locale.accept}, timeout=SERP_TIMEOUT)
            if page is None:
                reasons.append(f"html {err}"); return []
            res = self.parse_html(page, num_results)
            if not res:
                reasons.append(f"html 0 kartu ({detect_block(html_of(page)) or 'layout tidak dikenali'})")
            return res

        async def lite():
            page, err = await serp_get("https://lite.duckduckgo.com/lite/", params={k: v for k, v in data.items() if v}, headers={"Accept-Language": ctx.locale.accept}, timeout=SERP_TIMEOUT)
            if page is None:
                reasons.append(f"lite {err}"); return []
            res = self.parse_lite(page, num_results)
            if not res:
                reasons.append(f"lite 0 hasil ({detect_block(html_of(page)) or 'layout tidak dikenali'})")
            return res

        results = await hedged([html_post, lite], delay=1.0)
        self.last_status = f"{len(results)} hasil ({data['kl']})" if results else "; ".join(reasons) or "0 hasil"
        return results

    def parse_html(self, page, n: int) -> List[MultiSearchResult]:
        out: List[MultiSearchResult] = []
        for card in page.css("div.result:not(.result--ad), div.web-result"):
            links = card.css("a.result__a")
            if not links:
                continue
            title = self._clean_text(links[0].get_all_text() or "")
            url = unwrap_url(links[0].attrib.get("href", ""))
            if not title or not url.startswith("http"):
                continue
            sn = card.css(".result__snippet")
            out.append(self._mk(title, url, self._clean_text(sn[0].get_all_text() or "") if sn else "", len(out) + 1))
            if len(out) >= n:
                break
        return out

    def parse_lite(self, page, n: int) -> List[MultiSearchResult]:
        out: List[MultiSearchResult] = []
        links, snips = page.css("a.result-link"), page.css("td.result-snippet")
        for i, a in enumerate(links):
            title = self._clean_text(a.get_all_text() or "")
            url = unwrap_url(a.attrib.get("href", ""))
            if not title or not url.startswith("http"):
                continue
            out.append(self._mk(title, url, self._clean_text(snips[i].get_all_text() or "") if i < len(snips) else "", len(out) + 1))
            if len(out) >= n:
                break
        return out
