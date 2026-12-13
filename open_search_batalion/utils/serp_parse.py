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


# --------------------------------------------------------------------------
# Google "mobile / Opera Mini" HTML: server-rendered (no JavaScript needed).
# Organic cards look like:
#   <a href="/url?...&q=<real url OR opaque token>"><h3>Title</h3><div>breadcrumb</div></a>
#   <div>snippet text</div>
# Opaque tokens (q=CAES...) must be resolved with one extra redirect request.
# --------------------------------------------------------------------------
from html import unescape as _unescape
from urllib.parse import parse_qs as _parse_qs, unquote as _unquote, urlparse as _urlparse


def extract_google_mobile(html: str, limit: int = 30) -> List[Dict[str, str]]:
    """Return [{title, url (may be a /url redirect path if opaque), snippet, needs_resolve}]."""
    try:
        from lxml import html as lh

        root = lh.fromstring(html)
    except Exception:
        return []
    out: List[Dict[str, str]] = []
    seen = set()
    for a in root.xpath("//a[starts-with(@href,'/url?')][.//h3]"):
        href = _unescape(a.get("href", ""))
        title = _clean(" ".join(a.xpath(".//h3//text()")))
        if not title:
            continue
        q = _parse_qs(_urlparse(href).query).get("q", [""])[0]
        needs_resolve = False
        if q.startswith(("http://", "https://")):
            url = _unquote(q)
        else:
            url, needs_resolve = href, True
        if url in seen:
            continue
        # snippet: first sibling block after the <a>'s wrapper that has real prose
        snippet = ""
        node = a.getparent()
        for _ in range(3):
            if node is None:
                break
            sib = node.getnext()
            if sib is not None:
                txt = _clean(" ".join(sib.xpath(".//text()")))
                if len(txt) >= 20 and not _CHROME.match(txt):
                    snippet = txt[:320]
                    break
            node = node.getparent()
        if needs_resolve is False and not _is_result_url(url):
            continue
        seen.add(url)
        out.append({"title": title, "url": url, "snippet": snippet, "needs_resolve": needs_resolve})
        if len(out) >= limit:
            break
    return out
