"""Rank fusion + URL canonicalisation for multi-engine results."""
from typing import Dict, List
from urllib.parse import urlparse

_TRACKING = ("utm_", "fbclid", "gclid", "ref=", "ref_src")


def canonical_url(url: str) -> str:
    """Normalise a URL so the same page from different engines collapses to one key."""
    try:
        p = urlparse(url.strip())
        host = p.netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        query = "&".join(q for q in p.query.split("&") if q and not q.startswith(_TRACKING))
        path = p.path.rstrip("/") or "/"
        return f"{host}{path}" + (f"?{query}" if query else "")
    except Exception:
        return url.lower().strip()


def reciprocal_rank_fusion(per_engine: Dict[str, list], k: int = 60) -> List[list]:
    """Group results by canonical URL and rank groups by RRF score.

    Returns a list of groups; each group is every MultiSearchResult object that
    points at the same page (so content can be fetched once and shared)."""
    groups: Dict[str, list] = {}
    scores: Dict[str, float] = {}
    for results in per_engine.values():
        for rank, r in enumerate(results):
            key = canonical_url(r.real_url or r.url)
            groups.setdefault(key, []).append(r)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank + 1)
    order = sorted(groups, key=lambda x: scores[x], reverse=True)
    return [groups[key] for key in order]
