"""Resilient search-page fetcher.

Tries Scrapling first (browser TLS fingerprint). If Scrapling is unavailable or
raises (curl_cffi not supported on this platform, DNS/TLS errors, ...) or the engine
answers with a non-200, it retries once with plain httpx. Always returns a reason
string on failure so the caller can report WHY a search came back empty.
"""
import time
from typing import Any, Dict, Optional, Tuple

import httpx

from open_search_batalion.logging.logger import logger

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
_HEADERS = {
    "User-Agent": _UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def html_of(page) -> str:
    """Full HTML of a page. NOTE: Scrapling's page.text is EMPTY for whole documents; use html_content/body."""
    h = getattr(page, "html_content", None)
    if h:
        return str(h)
    b = getattr(page, "body", None)
    if b:
        return b.decode("utf-8", "replace") if isinstance(b, (bytes, bytearray)) else str(b)
    return getattr(page, "text", "") or ""


def detect_block(html: str, url: str = "") -> Optional[str]:
    """Human-readable reason if `html` is a captcha / consent / JS-wall instead of results."""
    low = (html or "")[:60000].lower()
    if "/sorry/" in url or "unusual traffic" in low or "detected unusual traffic" in low:
        return "diblokir (captcha / unusual traffic)"
    if "enablejs" in low and len(html) < 12000:
        return "mesin meminta JavaScript (enablejs)"
    if "consent.google" in low or "consent.yahoo" in low or "guce.yahoo" in url:
        return "halaman persetujuan cookie (consent)"
    if len(html) < 20000 and any(k in low for k in ("g-recaptcha", "h-captcha", "captcha-form", "verify you are a human", "are you a robot", "bots use duckduckgo", "anomaly-modal")):
        return "captcha anti-bot"
    return None


async def hedged(factories, delay: float = 1.0):
    """Run factories[0]; if it has not produced results after `delay` s (or fails), start the next one too.
    Returns the first NON-EMPTY result list, else the last (empty) one. Losers are cancelled."""
    import asyncio

    pending, started, last = set(), 0, []
    def launch():
        nonlocal started
        pending.add(asyncio.ensure_future(factories[started]())); started += 1
    launch()
    try:
        while pending:
            can_more = started < len(factories)
            done, _ = await asyncio.wait(pending, timeout=delay if can_more else None, return_when=asyncio.FIRST_COMPLETED)
            pending -= done
            for t in done:
                if not t.cancelled() and t.exception() is None:
                    last = t.result()
                    if last:
                        return last
            if can_more:
                launch()
        return last
    finally:
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)


class SerpPage:
    """Minimal page object with the bits the engines use: status, text, body, css()."""

    def __init__(self, status: int, text: str):
        from scrapling.parser import Selector

        self.status = status
        self.text = text
        self.body = text.encode("utf-8", "ignore")
        self._sel = Selector(content=text) if text else None

    def css(self, query: str):
        return self._sel.css(query) if self._sel is not None else []


async def serp_get(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 5.0,
    method: str = "GET",
    data: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[Any], Optional[str]]:
    """Return (page, None) on success or (None, reason) on failure."""
    start = time.monotonic()
    reason = ""
    try:
        from scrapling.fetchers import AsyncFetcher

        if method == "POST":
            page = await AsyncFetcher.post(url, data=data, params=params, headers=headers, stealthy_headers=True, timeout=timeout, retries=1)
        else:
            page = await AsyncFetcher.get(url, params=params, headers=headers, stealthy_headers=True, timeout=timeout, retries=1)
        if page.status == 200:
            return page, None
        reason = f"HTTP {page.status}"
    except Exception as e:  # network/TLS/platform problems
        reason = f"{type(e).__name__}: {str(e).split('. See')[0][:80]}"
    logger.debug("serp scrapling failed (%s) for %s -> httpx fallback", reason, url)

    left = timeout - (time.monotonic() - start)
    if left < 0.8:
        return None, reason
    try:
        h = dict(_HEADERS)
        h.update(headers or {})
        async with httpx.AsyncClient(follow_redirects=True, headers=h) as c:
            r = await (c.post(url, data=data, params=params, timeout=left) if method == "POST" else c.get(url, params=params, timeout=left))
        if r.status_code == 200 and r.text:
            return SerpPage(200, r.text), None
        return None, f"{reason[:70]}; httpx HTTP {r.status_code}"
    except Exception as e:
        return None, f"{reason[:70]}; httpx {type(e).__name__}"


async def get_json(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 5.0,
) -> Tuple[Optional[Any], Optional[str]]:
    """GET a JSON API with httpx. Returns (obj, None) or (None, reason)."""
    try:
        h = {"User-Agent": _UA, "Accept": "application/json"}
        h.update(headers or {})
        async with httpx.AsyncClient(follow_redirects=True, headers=h) as c:
            r = await c.get(url, params=params, timeout=timeout)
        if r.status_code != 200:
            return None, f"HTTP {r.status_code}"
        return r.json(), None
    except Exception as e:
        return None, f"{type(e).__name__}: {str(e).split('. See')[0][:70]}"
