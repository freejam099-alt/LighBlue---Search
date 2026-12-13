"""Structure-agnostic SERP parsing: works even when class names change.

Idea: a result is an <a href=external> that wraps (or sits inside) a heading (h3 / role=heading).
The card is the highest ancestor that still contains exactly ONE heading; the snippet is the best
text block of that card that is not the title, the breadcrumb or UI chrome.
"""
import re
from typing import Dict, List, Tuple

from open_search_batalion.utils.serp_urls import unwrap_url

_CHROME = re.compile(r"^(translate this page|terjemahkan halaman ini|cached|similar|more results|read more|selengkapnya)$", re.I)
_CRUMB = re.compile(r"(›|»|^https?://|^[\w.-]+\.[a-z]{2,}(/|\s|$))")
_SKIP_HOSTS = ("webcache.googleusercontent.com", "translate.google.", "accounts.google.", "maps.google.", "policies.google.")


def _clean(t: str) -> str:
    return " ".join((t or "").split())


def _is_result_url(u: str) -> bool:
    if not u.startswith(("http://", "https://")):
        return False
    from urllib.parse import urlparse
    p = urlparse(u)
    h = p.netloc.lower()
    if any(h.startswith(s) or s in h for s in _SKIP_HOSTS):
        return False
    if "google." in h and p.path in ("/search", "/imgres", "/maps", "/preferences", "/advanced_search"):
        return False
    return True


def _anchor_for(h):
    a = h
    for _ in range(4):  # heading inside an anchor
        a = a.parent
        if a is None:
            break
        if a.tag == "a":
            return a
    inner = h.css("a[href]")
    return inner[0] if inner else None


def _card_of(a, h):
    card, node = a, a
    for _ in range(6):
        node = node.parent
        if node is None or node.tag in ("body", "html"):
            break
        if len(node.css("h3, div[role='heading']")) > 1:
            break
        card = node
    return card


def _snippet(card, title: str) -> str:
    try:
        lines = [_clean(x) for x in card.get_all_text(separator="\n").split("\n")]
    except Exception:
        return ""
    keep = [x for x in lines if x and x != title and not _CHROME.match(x) and not _CRUMB.search(x[:60]) and len(x) >= 25]
    if not keep:
        return ""
    best = max(keep, key=len)
    return best[:320]


def extract_heading_results(page, limit: int = 30) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen = set()
    for h in page.css("h3, div[role='heading']"):
        a = _anchor_for(h)
        if a is None:
            continue
        url = unwrap_url(a.attrib.get("href", ""))
        title = _clean(h.get_all_text())
        if not title or not _is_result_url(url) or url in seen:
            continue
        seen.add(url)
        out.append({"title": title, "url": url, "snippet": _snippet(_card_of(a, h), title)})
        if len(out) >= limit:
            break
    return out
