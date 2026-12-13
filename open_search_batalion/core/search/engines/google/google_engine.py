"""Google web search.

Strategy chain (stops at the first that yields results; every failure leaves a readable reason):
  1. Official Custom Search JSON API  -- if GOOGLE_API_KEY + GOOGLE_CSE_ID are set (free: 100 queries/day).
     This is the only fully reliable way to use Google from a server.
  2. HTML results page, JavaScript-free "Web" view (udm=14), with locale (hl/gl/lr), freshness (tbs),
     consent-bypass cookies and Scrapling's browser TLS fingerprint. Layout-agnostic parsing
     (heading+anchor detection) so class-name changes do not break it. Result pages beyond the first
     are fetched concurrently (Google ignores num>10 now).
  3. Legacy basic-HTML view (gbv=1).
Google often answers servers with a captcha or a JavaScript wall; the status line says which.
"""
import asyncio
import math
import os
from typing import Dict, List, Optional, Tuple

from open_search_batalion.utils.lang import get_ctx
from open_search_batalion.utils.serp import detect_block, get_json, html_of, serp_get
from open_search_batalion.utils.serp_parse import extract_heading_results

from ...core.multi_engines import SERP_TIMEOUT, MultiSearchResult, SerpEngine

_TBS = {"day": "qdr:d", "week": "qdr:w", "month": "qdr:m", "year": "qdr:y"}
_DATE = {"day": "d1", "week": "w1", "month": "m1", "year": "y1"}
_COOKIE = "CONSENT=YES+cb.20240101-00-p0.en+FX+000; SOCS=CAESEwgDEgk0ODE3Nzk3MjQaAmVuIAEaBgiA_LyaBg"


class GoogleSearchEngine(SerpEngine):
    def __init__(self):
        super().__init__("Google", "https://www.google.com")
        self.search_url = f"{self.base_url}/search"

    async def _search_html(self, query: str, num_results: int) -> List[MultiSearchResult]:
        reasons: List[str] = []
        key, cx = os.getenv("GOOGLE_API_KEY"), os.getenv("GOOGLE_CSE_ID")
        if key and cx:
            res, why = await self._api(query, num_results, key, cx)
            if res:
                self.last_status = f"{len(res)} hasil (API resmi)"
                return res
            reasons.append(f"api {why}")
        for mode in ("udm14", "basic"):
            res, why = await self._html(query, num_results, mode)
            if res:
                self.last_status = f"{len(res)} hasil (HTML {mode})"
                return res
            reasons.append(f"{mode}: {why}")
            if why and any(k in why for k in ("diblokir", "JavaScript", "consent", "DNSError", "ConnectError", "Timeout")):
                break  # a block page / dead network will not go away with another view
        hint = "" if (key and cx) else " | tip: isi GOOGLE_API_KEY + GOOGLE_CSE_ID agar andal"
        self.last_status = "; ".join(reasons) + hint
        return []

    # ---------------------------------------------------------------- official API
    async def _api(self, query: str, n: int, key: str, cx: str) -> Tuple[List[MultiSearchResult], str]:
        ctx = get_ctx(query)
        loc = ctx.locale

        async def page(start: int):
            params = {"key": key, "cx": cx, "q": query, "num": 10, "start": start, "hl": loc.hl, "gl": loc.country}
            if loc.lang != "en":
                params["lr"] = f"lang_{loc.lang}"
            if ctx.time_range in _DATE:
                params["dateRestrict"] = _DATE[ctx.time_range]
            return await get_json("https://www.googleapis.com/customsearch/v1", params=params, timeout=SERP_TIMEOUT)

        starts = [1 + 10 * i for i in range(min(3, math.ceil(n / 10)))]
        outs = await asyncio.gather(*[page(s) for s in starts])
        res: List[MultiSearchResult] = []
        why = ""
        for data, err in outs:
            if data is None:
                why = why or err or "gagal"
                continue
            for it in data.get("items", []):
                if it.get("link") and it.get("title"):
                    res.append(self._mk(self._clean_text(it["title"]), it["link"], self._clean_text(it.get("snippet", "")), len(res) + 1))
        return res[:n], why or "0 item"

    # ---------------------------------------------------------------- HTML
    async def _html(self, query: str, n: int, mode: str) -> Tuple[List[MultiSearchResult], str]:
        ctx = get_ctx(query)
        loc = ctx.locale

        async def page(start: int) -> Tuple[List[Dict[str, str]], Optional[str]]:
            params = {"q": query, "hl": loc.hl, "gl": loc.country, "start": start, "pws": 0, "ie": "UTF-8", "oe": "UTF-8"}
            params["udm" if mode == "udm14" else "gbv"] = 14 if mode == "udm14" else 1
            if loc.lang != "en":
                params["lr"] = f"lang_{loc.lang}"
            if ctx.time_range in _TBS:
                params["tbs"] = _TBS[ctx.time_range]
            pg, err = await serp_get(self.search_url, params=params, headers={"Accept-Language": loc.accept, "Cookie": _COOKIE}, timeout=SERP_TIMEOUT)
            if pg is None:
                return [], err
            items = extract_heading_results(pg, 15)
            if not items:
                html = html_of(pg)
                return [], detect_block(html, getattr(pg, "url", "") or "") or f"0 kartu terbaca ({len(html)} byte, layout tidak dikenali)"
            return items, None

        starts = [10 * i for i in range(min(3, math.ceil(n / 10)))]
        outs = await asyncio.gather(*[page(s) for s in starts])
        res: List[MultiSearchResult] = []
        seen = set()
        why = ""
        for items, err in outs:
            if err:
                why = why or err
            for r in items:
                if r["url"] not in seen:
                    seen.add(r["url"])
                    res.append(self._mk(r["title"], r["url"], r["snippet"], len(res) + 1))
        return res[:n], why or "0 hasil"
