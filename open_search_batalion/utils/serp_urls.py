"""Unwrap search-engine tracking redirects to the real target URL."""
import base64
import re
from urllib.parse import parse_qs, unquote, urlparse


def unwrap_url(url: str) -> str:
    """Bing /ck/a (u=a1<base64>), Yahoo RU=<urlenc>, DuckDuckGo uddg=, Google /url?q=. Else unchanged."""
    if not url:
        return url
    if url.startswith("//"):
        url = "https:" + url
    elif url.startswith("/url?"):
        url = "https://www.google.com" + url
    try:
        p = urlparse(url)
        host = p.netloc.lower()
        q = parse_qs(p.query)
        if host.endswith("bing.com") and p.path.startswith("/ck/") and "u" in q:
            v = q["u"][0]
            if v.startswith("a1"):
                v = v[2:]
            v += "=" * (-len(v) % 4)
            real = base64.urlsafe_b64decode(v.encode()).decode("utf-8", "ignore")
            if real.startswith("http"):
                return real
        if host.endswith("yahoo.com") and "/RU=" in url:
            m = re.search(r"/RU=([^/]+)/R[KV]=", url)
            if m:
                return unquote(m.group(1))
        if host.endswith("duckduckgo.com") and "uddg" in q:
            return q["uddg"][0]
        if "google." in host and p.path == "/url":
            for k in ("q", "url"):
                if k in q and q[k][0].startswith("http"):
                    return q[k][0]
    except Exception:
        pass
    return url
