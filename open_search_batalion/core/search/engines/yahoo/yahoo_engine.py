"""Yahoo web search -- rewritten: decodes r.search.yahoo.com redirects (RU=), follows query language,
detects the consent wall, and falls back to layout-agnostic parsing when class names change."""
from typing import List

from open_search_batalion.utils.lang import get_ctx
from open_search_batalion.utils.serp import detect_block, html_of, serp_get
from open_search_batalion.utils.serp_parse import extract_heading_results
from open_search_batalion.utils.serp_urls import unwrap_url

from ...core.multi_engines import SERP_TIMEOUT, MultiSearchResult, SerpEngine

_AGE = {"day": "d", "week": "w", "month": "m"}


class YahooSearchEngine(SerpEngine):
    def __init__(self):
        super().__init__("Yahoo", "https://search.yahoo.com")
        self.search_url = f"{self.base_url}/search"

    async def _search_html(self, query: str, num_results: int) -> List[MultiSearchResult]:
        ctx = get_ctx(query)
        params = {"p": query, "n": min(max(num_results, 10), 30), "ei": "UTF-8", "nojs": 1}
        if ctx.locale.lang != "en":
            params["vl"] = f"lang_{ctx.locale.lang}"
        if ctx.time_range in _AGE:
            params["btf"] = _AGE[ctx.time_range]
        page, err = await serp_get(self.search_url, params=params, headers={"Accept-Language": ctx.locale.accept}, timeout=SERP_TIMEOUT)
        if page is None:
            self.last_status = f"gagal: {err}"
            return []
        html = html_of(page)
        results = self.parse(page, num_results)
        self.last_status = f"{len(results)} hasil" if results else f"0 kartu ({len(html)} byte; {detect_block(html, getattr(page, 'url', '') or '') or 'layout tidak dikenali'})"
        return results

    def parse(self, page, n: int) -> List[MultiSearchResult]:
        out: List[MultiSearchResult] = []
        for card in page.css("div.algo-sr, div.algo, #web li div.dd.algo"):
            links = card.css("h3 a, div.compTitle a")
            if not links:
                continue
            h3 = card.css("h3")
            title = self._clean_text((h3[0] if h3 else links[0]).get_all_text() or "")
            url = unwrap_url(links[0].attrib.get("href", ""))
            if not title or not url.startswith("http"):
                continue
            sn = card.css("div.compText, p.s-desc, span.fc-falcon, p.fc-falcon")
            out.append(self._mk(title, url, self._clean_text(sn[0].get_all_text() or "") if sn else "", len(out) + 1))
            if len(out) >= n:
                return out
        if not out:
            for r in extract_heading_results(page, n):
                if "yahoo.com" not in r["url"]:
                    out.append(self._mk(r["title"], r["url"], r["snippet"], len(out) + 1))
        return out
