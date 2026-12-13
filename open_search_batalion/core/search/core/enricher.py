"""Fetch page content for fused result groups.

Algorithm (tuned for "N results with content in ~5s"):
  1. Over-fetch: start N + 50% (max +10) candidate pages at once, so slow/hung pages
     are replaced by the next-ranked ones instead of being waited for.
  2. Stop the moment N pages have content (or the deadline hits); cancel the rest.
  3. Content is stored as soon as a page is parsed (never lost to a later cut-off).
  4. Pages are cached in memory (LRU, TTL) so repeated URLs cost nothing.
  5. Optional shallow crawl (top 3 pages x 2 links) only with the time that is left.
"""
import asyncio
import math
import os
import time
from collections import OrderedDict
from typing import Dict, List, Optional, Tuple

from open_search_batalion.core.search.core.multi_engines import BaseSearchEngine
from open_search_batalion.logging.logger import logger

CACHE_MAX = int(os.getenv("OSB_PAGE_CACHE_MAX", "600"))
CACHE_TTL = float(os.getenv("OSB_PAGE_CACHE_TTL", "900"))
_cache: "OrderedDict[str, Tuple[float, str, list, str]]" = OrderedDict()


def _cache_get(url: str):
    hit = _cache.get(url)
    if not hit:
        return None
    if time.monotonic() - hit[0] > CACHE_TTL:
        _cache.pop(url, None)
        return None
    _cache.move_to_end(url)
    return hit[1:]


def _cache_put(url: str, text: str, links: list, title: str) -> None:
    _cache[url] = (time.monotonic(), text, links, title)
    _cache.move_to_end(url)
    while len(_cache) > CACHE_MAX:
        _cache.popitem(last=False)


async def _load_page(helper: BaseSearchEngine, url: str):
    """Return (text, links, title) for url, from cache or network. None on failure."""
    hit = _cache_get(url)
    if hit:
        return hit
    from open_search_batalion.utils.dom import parse_page_async

    html = await helper._fetch_page_content(url)
    if not html:
        return None
    text, links, title = await parse_page_async(html, url)
    _cache_put(url, text, links, title)
    return text, links, title


async def _enrich_group(helper: BaseSearchEngine, group: list) -> bool:
    rep = group[0]
    target = rep.real_url or rep.url
    try:
        page = await _load_page(helper, target)
        if not page:
            return False
        text, links, _ = page
        for r in group:  # share with every engine that returned this page
            r.full_content, r.internal_links = text, links
        return True
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.debug(f"enrich failed for {target}: {e}")
        return False


async def _shallow_crawl(helper: BaseSearchEngine, groups: List[list], deadline: float) -> None:
    """Second level for the top pages, bounded by the time that is left."""

    async def one(group: list, link: str):
        page = await _load_page(helper, link)
        if not page:
            return link, None
        text, links, title = page
        return link, {
            "title": title,
            "content_preview": text[:500] + ("..." if len(text) > 500 else ""),
            "content_length": len(text),
            "internal_links": links,
        }

    jobs = []
    for g in groups:
        for link in (g[0].internal_links or [])[:2]:
            jobs.append((g, asyncio.create_task(one(g, link))))
    if not jobs:
        return
    await asyncio.wait([t for _, t in jobs], timeout=max(0.0, deadline - time.monotonic()))
    collected: Dict[int, dict] = {}
    for g, t in jobs:
        if t.done() and not t.cancelled() and t.exception() is None:
            link, data = t.result()
            if data:
                collected.setdefault(id(g), {})[link] = data
        else:
            t.cancel()
    await asyncio.gather(*[t for _, t in jobs], return_exceptions=True)
    for g in groups:
        data = collected.get(id(g))
        if data:
            for r in g:
                r.second_level_content = data


async def enrich_groups(
    groups: List[list],
    target: Optional[int] = None,
    follow_links: bool = False,
    max_depth: int = 1,
    deadline: Optional[float] = None,
) -> int:
    """Return how many pages got content. `groups` is ranked best-first."""
    if not groups:
        return 0
    target = min(target or len(groups), len(groups))
    extra = min(10, math.ceil(target * 0.5))
    candidates = groups[: target + extra]
    helper = BaseSearchEngine("enricher", "")
    if deadline is not None:
        helper.page_timeout = max(0.5, min(4.0, deadline - time.monotonic()))

    tasks = {asyncio.create_task(_enrich_group(helper, g)): g for g in candidates}
    pending = set(tasks)
    ok_groups: List[list] = []
    while pending and len(ok_groups) < target:
        remaining = None if deadline is None else deadline - time.monotonic()
        if remaining is not None and remaining <= 0:
            break
        done, pending = await asyncio.wait(pending, timeout=remaining, return_when=asyncio.FIRST_COMPLETED)
        if not done:
            break
        for t in done:
            if not t.cancelled() and t.exception() is None and t.result():
                ok_groups.append(tasks[t])
    for t in pending:
        t.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
        logger.info("enrich: stopped with %d/%d pages (cut %d)", len(ok_groups), target, len(pending))

    if follow_links and max_depth > 1 and ok_groups and deadline is not None:
        left = deadline - time.monotonic()
        if left > 1.0:
            ranked = [g for g in candidates if g in ok_groups][:3]
            await _shallow_crawl(helper, ranked, time.monotonic() + min(left, 2.0))
    return len(ok_groups)
