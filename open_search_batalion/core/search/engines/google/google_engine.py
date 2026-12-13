"""Google web search.

Strategy chain (stops at the first that yields results; every failure leaves a readable reason):
  0. NO API KEY NEEDED -- "mobile" server-rendered HTML (Opera Mini User-Agent). Google serves this
     view without JavaScript, with titles + snippets; opaque result links are resolved concurrently.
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
import time
from urllib.parse import unquote, urlparse

import httpx
from html import unescape as html_unescape
from typing import Dict, List, Optional, Tuple

from open_search_batalion.utils.lang import get_ctx
from open_search_batalion.utils.serp import detect_block, get_json, html_of, serp_get
from open_search_batalion.utils.serp_parse import extract_google_mobile, extract_heading_results

from ...core.multi_engines import SERP_TIMEOUT, MultiSearchResult, SerpEngine

_TBS = {"day": "qdr:d", "week": "qdr:w", "month": "qdr:m", "year": "qdr:y"}
_DATE = {"day": "d1", "week": "w1", "month": "m1", "year": "y1"}
_MOBILE_UAS = (
    "Opera/9.80 (Android; Opera Mini/36.2.2254/119.132; U; id) Presto/2.12.423 Version/12.16",
    "Opera/9.80 (Android; Opera Mini/12.0.1987/37.7327; U; en) Presto/2.12.423 Version/12.16",
    "Opera/9.80 (Android; Opera Mini/8.0.1807/36.1609; U; en) Presto/2.12.423 Version/12.16",
)
_MOBILE_UA = _MOBILE_UAS[0]
_RESOLVED: Dict[str, Tuple[float, str]] = {}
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
        res, why = await self._mobile(query, num_results)
        if res:
            self.last_status = f"{len(res)} hasil (Google mobile HTML, tanpa API key)"
            return res
        reasons.append(f"mobile: {why}")
        if why and any(k in why for k in ("diblokir", "captcha")):
            self.last_status = "; ".join(reasons)
            return []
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

    # ---------------------------------------------------------------- mobile HTML (no key)
    async def _resolve(self, client: httpx.AsyncClient, path: str, sem: asyncio.Semaphore) -> str:
        """Follow Google's /url?... redirect once to learn the real target.

        Uses ONE shared keep-alive client (a burst of brand-new connections makes some resolvers fail DNS),
        a small concurrency cap, and retries on Google's random 403/429.
        """
        hit = _RESOLVED.get(path)
        if hit and time.time() - hit[0] < 3600:
            return hit[1]
        import re as _re

        async with sem:
            for attempt in range(8):
                try:
                    r = await client.get("https://www.google.com" + path, follow_redirects=False, headers={"User-Agent": _MOBILE_UAS[attempt % len(_MOBILE_UAS)]})
                    loc = r.headers.get("location", "")
                    if not loc and r.status_code == 200:
                        m = _re.search(r'HREF="(https?://[^"]+)"', r.text, _re.I)
                        loc = html_unescape(m.group(1)) if m else ""
                    if loc.startswith("http"):
                        _RESOLVED[path] = (time.time(), loc)
                        if len(_RESOLVED) > 2000:
                            _RESOLVED.clear()
                        return loc
                    if r.status_code == 404:
                        return ""
                except Exception:
                    pass
                # 403/429, or a 200 JS-interstitial instead of the redirect: Google answers this randomly -> retry
                await asyncio.sleep(0.1 * (attempt + 1))
        return ""

    async def _mobile(self, query: str, n: int) -> Tuple[List[MultiSearchResult], str]:
        ctx = get_ctx(query)
        loc = ctx.locale
        headers = {"User-Agent": _MOBILE_UA, "Accept-Language": loc.accept, "Cookie": _COOKIE}
        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(headers=headers, timeout=SERP_TIMEOUT, http2=False) as c:

                async def page(start: int):
                    params = {"q": query, "hl": loc.hl, "gl": loc.country, "start": start, "pws": 0, "ie": "UTF-8", "oe": "UTF-8"}
                    if loc.lang != "en":
                        params["lr"] = f"lang_{loc.lang}"
                    if ctx.time_range in _TBS:
                        params["tbs"] = _TBS[ctx.time_range]
                    last = "0 kartu terbaca"
                    # Google randomly answers 403/429 to this view (per-connection), so retry on a fresh connection.
                    for attempt in range(5):
                        try:
                            r = await c.get(self.search_url, params=params, follow_redirects=True, headers={"User-Agent": _MOBILE_UAS[attempt % len(_MOBILE_UAS)]})
                        except Exception as e:
                            last = type(e).__name__
                            continue
                        if r.status_code in (403, 429, 503):
                            last = f"HTTP {r.status_code}"
                            await asyncio.sleep(0.15 * (attempt + 1))
                            continue
                        if r.status_code != 200:
                            return [], f"HTTP {r.status_code}"
                        items = extract_google_mobile(r.text, 20)
                        if items:
                            return items, None
                        block = detect_block(r.text, str(r.url))
                        if block and "captcha" in block:
                            return [], block
                        last = block or "0 kartu terbaca"
                    return [], last

                starts = [10 * i for i in range(min(3, math.ceil(n / 10)))]
                outs = await asyncio.gather(*[page(s) for s in starts], return_exceptions=True)
                raw, why = [], ""
                for o in outs:
                    if isinstance(o, Exception):
                        why = why or f"{type(o).__name__}"
                        continue
                    items, err = o
                    if err:
                        why = why or err
                    raw.extend(items)
                # resolve opaque redirect tokens concurrently
                need = [r for r in raw if r["needs_resolve"]]
                sem = asyncio.Semaphore(6)
                # separate, cookie-less client: with the consent cookie Google answers most redirects with an interstitial
                async with httpx.AsyncClient(headers={"User-Agent": _MOBILE_UAS[0]}, timeout=SERP_TIMEOUT) as rc:
                    urls = await asyncio.gather(*[self._resolve(rc, r["url"], sem) for r in need]) if need else []
                for r, u in zip(need, urls):
                    # Google rate-limits redirect look-ups (a handful per window per IP). When one is refused we
                    # KEEP the result with Google's own redirect link, which still lands on the real page when opened.
                    r["url"] = u or ("https://www.google.com" + r["url"])
        except Exception as e:
            return [], f"{type(e).__name__}"
        res: List[MultiSearchResult] = []
        seen = set()
        for r in raw:
            u = r["url"]
            host = urlparse(u).netloc.lower()
            if not u.startswith("http") or u in seen:
                continue
            if "google." in host and not u.startswith("https://www.google.com/url?"):
                continue
            seen.add(u)
            res.append(self._mk(r["title"], u, r["snippet"], len(res) + 1))
        self.last_status = f"{len(res)} hasil dalam {time.monotonic() - t0:.1f}s"
        return res[:n], why or "0 hasil"
