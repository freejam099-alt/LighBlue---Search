"""Fast page fetcher for content extraction.

* One pooled httpx client (keep-alive, big connection pool) instead of building a
  new TLS session per request.
* Reads at most MAX_BYTES of an HTML response (huge pages are truncated, not awaited).
* Skips non-HTML content types immediately.
* No retries. Falls back to the Scrapling (TLS-fingerprint) fetcher only when the
  site actively blocks us (403/429/503) and there is still time left.
"""
import asyncio
import os
import time
from typing import Optional, Tuple

import httpx

from open_search_batalion.logging.logger import logger

MAX_BYTES = int(os.getenv("OSB_MAX_PAGE_BYTES", str(600_000)))
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
    "Accept-Language": "en-US,en;q=0.9",
}
_clients: dict = {}


def _client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    c = _clients.get(id(loop))
    if c is None or c.is_closed:
        c = httpx.AsyncClient(
            headers=_HEADERS,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=100, keepalive_expiry=60),
        )
        _clients[id(loop)] = c
    return c


async def _http_get(url: str, timeout: float = 4.0) -> Tuple[int, str]:
    """GET `url`; return (status, html_text). Raises on network errors/timeouts."""
    async with _client().stream("GET", url, timeout=httpx.Timeout(timeout, connect=min(timeout, 2.5))) as r:
        ctype = r.headers.get("content-type", "")
        if r.status_code == 200 and ctype and "html" not in ctype and "text" not in ctype and "xml" not in ctype:
            return 415, ""
        buf = bytearray()
        async for chunk in r.aiter_bytes():
            buf += chunk
            if len(buf) >= MAX_BYTES:
                break
        enc = r.encoding or "utf-8"
        return r.status_code, bytes(buf).decode(enc, "replace")


async def fetch_html_fast(url: str, timeout: float = 4.0) -> Optional[str]:
    start = time.monotonic()
    try:
        status, text = await _http_get(url, timeout)
        if status == 200 and text:
            return text
        blocked = status in (403, 429, 503)
    except (asyncio.TimeoutError, httpx.TimeoutException, TimeoutError):
        return None  # budget already spent
    except Exception as e:
        logger.debug("fast fetch failed for %s: %s", url, e)
        blocked = True
    left = timeout - (time.monotonic() - start)
    if blocked and left > 0.8:
        from open_search_batalion.utils.scrapling_client import fetch_html

        return await fetch_html(url, timeout=int(left), retries_override=0)
    return None
