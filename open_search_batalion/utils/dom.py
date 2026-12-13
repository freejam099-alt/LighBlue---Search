"""DOM helpers that work across Scrapling versions (css_first was removed in 0.4)."""
from typing import Any, Optional


def css_first(node: Any, query: str) -> Optional[Any]:
    """Return the first element matching `query`, or None."""
    try:
        found = node.css(query)
    except Exception:
        return None
    return found[0] if found else None


import concurrent.futures
from typing import List, Tuple
from urllib.parse import urljoin, urlparse

_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="osb-parse")


def parse_page(html: str, base_url: str, max_links: int = 10) -> Tuple[str, List[str], str]:
    """Parse the HTML ONCE and return (main_text, internal_links, title). CPU-bound: run via parse_page_async."""
    from scrapling.parser import Selector

    from open_search_batalion.core.content.extractors import UnifiedContentExtractor

    sel = Selector(content=html)
    text = UnifiedContentExtractor().extract_from_selector(sel)
    host = urlparse(base_url).netloc
    seen: dict = {}
    for a in sel.css("a[href]")[:300]:
        href = a.attrib.get("href", "")
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        absolute = urljoin(base_url, href)
        if urlparse(absolute).netloc == host:
            seen[absolute] = None
            if len(seen) >= max_links:
                break
    t = css_first(sel, "title")
    title = t.get_all_text(strip=True) if t else ""
    return text, list(seen), title


async def parse_page_async(html: str, base_url: str) -> Tuple[str, List[str], str]:
    import asyncio

    return await asyncio.get_running_loop().run_in_executor(_POOL, parse_page, html, base_url)
