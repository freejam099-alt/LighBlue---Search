#!/usr/bin/env python3
"""
Core website traversal functionality for OpenSearchBatalion.
Main WebsiteTraverser class for crawling and exploring websites.
"""

from open_search_batalion.utils.dom import css_first
import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urljoin, urlparse

import httpx
from scrapling.parser import Selector

from open_search_batalion.logging.logger import logger
from open_search_batalion.utils import clean_html_to_markdown, clean_text

# Configuration (env overridable)
import os
import time
from collections import defaultdict

MAX_DEPTH = 3
MAX_PAGES = 50
DELAY_BETWEEN_REQUESTS = 0.0  # kept for API compatibility; politeness is a per-host cap now
MAX_CONCURRENT_REQUESTS = int(os.getenv("OSB_CRAWL_CONCURRENCY", "16"))
MAX_PER_HOST = int(os.getenv("OSB_CRAWL_PER_HOST", "6"))
CRAWL_BUDGET = float(os.getenv("OSB_CRAWL_BUDGET", "25"))  # seconds for a whole crawl
PAGE_TIMEOUT = float(os.getenv("OSB_CRAWL_PAGE_TIMEOUT", "6"))
_SKIP_EXT = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".zip", ".gz", ".tar",
    ".mp4", ".mp3", ".avi", ".mov", ".woff", ".woff2", ".ttf", ".exe", ".dmg", ".pdf",
)


def _normalize(url: str) -> str:
    p = urlparse(url)
    path = p.path.rstrip("/") or "/"
    return f"{p.scheme}://{p.netloc}{path}" + (f"?{p.query}" if p.query else "")


class WebsiteTraverser:
    """Breadth-first website crawler.

    Replaces the old recursive crawler, which held a semaphore slot while waiting
    for its children (deadlock with >5 pages) and slept 0.5s per level. This one
    fetches each depth level concurrently, dedupes normalised URLs, parses every
    page once in a worker thread and stops at a hard time budget, returning
    whatever has been collected."""

    def __init__(self):
        self.visited_urls: Set[str] = set()
        self.pages: List[Dict[str, Any]] = []
        self.semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
        self._host_sems: Dict[str, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(MAX_PER_HOST))

    async def traverse_website(
        self,
        start_url: str,
        max_depth: int = MAX_DEPTH,
        max_pages: int = MAX_PAGES,
        delay: float = DELAY_BETWEEN_REQUESTS,
        budget: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        deadline = time.monotonic() + (CRAWL_BUDGET if budget is None else budget)
        logger.info(f"Starting crawl from {start_url} (depth {max_depth}, pages {max_pages})")
        self.visited_urls.clear()
        self.pages.clear()

        import itertools

        start = _normalize(start_url)
        self.visited_urls.add(start)
        queue: asyncio.PriorityQueue = asyncio.PriorityQueue()  # (depth, seq, url): breadth-first order
        seq = itertools.count()
        queue.put_nowait((0, next(seq), start_url))
        claimed = 0  # pages started (minus failures) -> never exceed max_pages

        async def worker():
            nonlocal claimed
            while True:
                depth, _, url = await queue.get()
                try:
                    if claimed >= max_pages or time.monotonic() >= deadline:
                        continue
                    claimed += 1
                    page = await self._fetch_page(url, deadline)
                    if not page:
                        claimed -= 1  # failed page does not use up the quota
                        continue
                    links = page.pop("_links", [])
                    if len(self.pages) < max_pages:
                        self.pages.append(page)
                    if depth < max_depth:
                        for link in links:
                            key = _normalize(link)
                            if key not in self.visited_urls and not key.lower().endswith(_SKIP_EXT):
                                self.visited_urls.add(key)
                                queue.put_nowait((depth + 1, next(seq), link))
                except Exception as e:
                    logger.debug(f"crawl worker error: {e}")
                finally:
                    queue.task_done()

        workers = [asyncio.create_task(worker()) for _ in range(MAX_CONCURRENT_REQUESTS)]
        try:
            await asyncio.wait_for(queue.join(), timeout=max(0.1, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            logger.info("Crawl budget reached; returning partial results")
        finally:
            for w in workers:
                w.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
        logger.info(f"Crawl completed: {len(self.pages)} pages")
        return self.pages

    async def _fetch_page(self, url: str, deadline: float) -> Optional[Dict[str, Any]]:
        """Fetch + parse one page. Never raises."""
        from open_search_batalion.utils.fast_fetch import fetch_html_fast

        host = urlparse(url).netloc
        try:
            async with self.semaphore, self._host_sems[host]:
                timeout = max(0.5, min(PAGE_TIMEOUT, deadline - time.monotonic()))
                html = await fetch_html_fast(url, timeout=timeout)
            if not html:
                return None
            loop = asyncio.get_running_loop()
            from open_search_batalion.utils.dom import _POOL

            title, content, links = await loop.run_in_executor(_POOL, self._analyze, html, url)
            return {
                "url": url,
                "title": title,
                "content": content,
                "html": html[:200_000],
                "status_code": 200,
                "timestamp": datetime.now().isoformat(),
                "_links": links,
            }
        except Exception as e:
            logger.debug(f"Failed to fetch {url}: {e}")
            return None

    def _analyze(self, html: str, url: str):
        """CPU work for one page, run in a worker thread."""
        return self._extract_title(html), self._extract_content(html), self._extract_links(html, url)

    def _extract_title(self, html: str) -> str:
        """Extract page title from HTML."""
        try:
            el = css_first(Selector(content=html), "title")
            return clean_text(el.get_all_text(strip=True)) if el else ""
        except Exception:
            return ""

    def _extract_content(self, html: str) -> str:
        """Extract main content from HTML."""
        try:
            return clean_html_to_markdown(html)
        except Exception:
            return ""

    def _extract_links(self, html: str, base_url: str) -> List[str]:
        """Extract links from HTML."""
        try:
            sel = Selector(content=html)
            seen: Set[str] = set()
            unique_links: List[str] = []
            for a_el in sel.css("a[href]"):
                href = a_el.attrib.get("href", "")
                if not href:
                    continue
                absolute_url = urljoin(base_url, href)
                if (
                    absolute_url.startswith("http")
                    and self._is_same_domain(base_url, absolute_url)
                    and absolute_url not in seen
                ):
                    seen.add(absolute_url)
                    unique_links.append(absolute_url)
            return unique_links
        except Exception as e:
            logger.debug(f"Error extracting links: {e}")
            return []

    def _is_same_domain(self, url1: str, url2: str) -> bool:
        """Check if two URLs belong to the same domain."""
        try:
            domain1 = urlparse(url1).netloc
            domain2 = urlparse(url2).netloc
            return domain1 == domain2
        except Exception:
            return False
