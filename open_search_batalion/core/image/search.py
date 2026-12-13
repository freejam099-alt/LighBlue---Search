"""search_image pipeline: collect -> fuse (RRF) -> filter -> relevance rank -> verify links -> top N."""
import asyncio
import math
import os
import re
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

from open_search_batalion.core.image import sources as S
from open_search_batalion.core.image.models import ImageResult
from open_search_batalion.core.image.net import FetchError, fetch_bytes
from open_search_batalion.core.image.similarity import image_info
from open_search_batalion.logging.logger import logger
from open_search_batalion.utils.query import _STOP_WORDS

SRC_BUDGET = float(os.getenv("OSB_IMAGE_SRC_BUDGET", "3.5"))
VERIFY_BUDGET = float(os.getenv("OSB_IMAGE_VERIFY_BUDGET", "2.5"))
_FORMAT_WORDS = {"png", "jpg", "jpeg", "gif", "svg", "webp", "download", "image", "images", "picture", "pictures", "photo",
                 "photos", "pic", "pics", "hd", "free", "transparent", "vector", "wallpaper", "icon", "icons", "official"}
_SIZE_MIN = {"large": 500, "medium": 200, "wallpaper": 1400}


def intent(query: str) -> Dict:
    words = re.findall(r"[a-z0-9]+", query.lower())
    want_ext = next((("jpg" if w == "jpeg" else w) for w in words if w in ("png", "jpg", "jpeg", "gif", "svg", "webp")), "")
    if "vector" in words and not want_ext:
        want_ext = "svg"
    tokens = [w for w in words if w not in _STOP_WORDS and w not in _FORMAT_WORDS and len(w) >= 2]
    return {"tokens": tokens, "want_ext": want_ext, "official": "official" in words}


def canonical_image(url: str) -> str:
    p = urlparse(url)
    host = p.netloc.lower().removeprefix("www.")
    q = "" if S._EXT_RE.search(p.path or "") else f"?{p.query}"
    return f"{host}{p.path}{q}"


def _filename(url: str) -> str:
    return (urlparse(url).path.rsplit("/", 1)[-1] or "").lower()


def fuse(per_source: Dict[str, List[ImageResult]], k: int = 60) -> List[ImageResult]:
    merged: Dict[str, ImageResult] = {}
    for results in per_source.values():
        for rank, r in enumerate(results):
            key = canonical_image(r.image_url)
            cur = merged.get(key)
            if cur is None:
                cur = merged[key] = r
                cur.engines = [r.engine]
                cur.score = 0.0
            else:
                if r.engine not in cur.engines:
                    cur.engines.append(r.engine)
                for f in ("thumbnail_url", "source_url", "title", "license", "creator"):
                    if not getattr(cur, f) and getattr(r, f):
                        setattr(cur, f, getattr(r, f))
                if not cur.width and r.width:
                    cur.width, cur.height = r.width, r.height
            cur.score += 1.0 / (k + rank + 1)
    return sorted(merged.values(), key=lambda x: x.score, reverse=True)


def rank(cands: List[ImageResult], it: Dict) -> None:
    """Combine fused rank with query relevance, size, format and domain signals (sets .score)."""
    if not cands:
        return
    top = max(c.score for c in cands) or 1.0
    tokens = it["tokens"]
    for c in cands:
        text = f"{c.title} {c.source_url} {_filename(c.image_url)}".lower()
        cov = (sum(1 for t in tokens if t in text) / len(tokens)) if tokens else 1.0
        px = (c.width * c.height) if c.width and c.height else 0
        size = min(1.0, math.sqrt(px) / 1200) if px else 0.3
        if it["want_ext"]:
            fmt = 1.0 if c.ext == it["want_ext"] else (0.4 if not c.ext else 0.0)
        else:
            fmt = 0.6 if c.ext in ("png", "jpg", "webp", "svg") else 0.3
        host = (urlparse(c.source_url).netloc + urlparse(c.image_url).netloc).lower()
        dom = 1.0 if any(len(t) >= 3 and t in host for t in tokens) else 0.0
        if it["official"] and dom:
            dom = 1.5
        c.score = round(0.45 * (c.score / top) + 0.30 * cov + 0.10 * size + 0.07 * fmt + 0.08 * min(dom, 1.5), 4)


async def collect(query: str, n: int, safe: bool, image_type: str, size: str, free_only: bool,
                  budget: float = SRC_BUDGET) -> Tuple[Dict[str, List[ImageResult]], Dict[str, str]]:
    fns = {"openverse": lambda: S.openverse_images(query, n, safe), "commons": lambda: S.commons_images(query, n, safe)}
    if not free_only:
        fns = {"bing": lambda: S.bing_images(query, n, safe, image_type, size),
               "duckduckgo": lambda: S.ddg_images(query, n, safe), **fns}
    tasks = {name: asyncio.create_task(fn()) for name, fn in fns.items()}
    await asyncio.wait(tasks.values(), timeout=budget)
    per, status = {}, {}
    for name, t in tasks.items():
        if not t.done():
            t.cancel()
            status[name] = "terlalu lambat (dilewati)"
        elif t.cancelled() or t.exception() is not None:
            status[name] = f"gagal: {t.exception()}" if not t.cancelled() else "dibatalkan"
        else:
            res, err = t.result()
            if res:
                per[name] = res
                status[name] = f"ok {len(res)}"
            else:
                status[name] = f"gagal: {err}"
    await asyncio.gather(*tasks.values(), return_exceptions=True)
    return per, status


def apply_filters(cands: List[ImageResult], image_type: str, size: str, min_w: int, min_h: int) -> List[ImageResult]:
    want = image_type if image_type in ("png", "jpg", "gif", "svg") else ""
    floor = _SIZE_MIN.get(size, 0)
    out = []
    for c in cands:
        if want and c.ext and c.ext != want:
            continue
        if c.width and c.height:
            if c.width < min_w or c.height < min_h or (floor and min(c.width, c.height) < floor):
                continue
        out.append(c)
    return out


async def verify(cands: List[ImageResult], budget: float = VERIFY_BUDGET) -> List[ImageResult]:
    """Probe the first bytes of each image: drop dead links, fill in real dimensions."""
    deadline = time.monotonic() + budget
    dead: set = set()

    async def probe(c: ImageResult):
        left = deadline - time.monotonic()
        if left <= 0.2:
            return
        origin = c.source_url or f"{urlparse(c.image_url).scheme}://{urlparse(c.image_url).netloc}/"
        try:
            data, _ = await fetch_bytes(c.image_url, timeout=min(3.0, left), max_bytes=65536, partial_ok=True,
                                        headers={"Referer": origin, "Range": "bytes=0-65535"})
            try:
                w, h, fmt = image_info(data)
                if not c.width:
                    c.width, c.height = w, h
                if fmt and not c.ext:
                    c.ext = "jpg" if fmt == "jpeg" else fmt
            except Exception:
                pass  # header not parseable in 64KB; content-type was image/*
            c.verified = "ok"
        except FetchError as e:
            msg = str(e)
            if any(x in msg for x in ("HTTP 401", "HTTP 403", "HTTP 429")):
                c.verified = "blocked"  # hotlink protection: may still open in a browser
            elif any(x in msg for x in ("HTTP 404", "HTTP 410", "bukan gambar", "alamat privat")):
                dead.add(id(c))
        except Exception:
            pass

    tasks = [asyncio.create_task(probe(c)) for c in cands]
    await asyncio.wait(tasks, timeout=budget + 0.3)
    for t in tasks:
        if not t.done():
            t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    live = [c for c in cands if id(c) not in dead]
    for c in live:
        c.score = round(c.score + (0.03 if c.verified == "ok" else -0.05 if c.verified == "blocked" else 0.0), 4)
    return live


async def search_images(query: str, num_results: int = 10, image_type: str = "any", size: str = "any",
                        min_width: int = 0, min_height: int = 0, safe: bool = True, verify_links: bool = True,
                        free_only: bool = False) -> Dict:
    t0 = time.monotonic()
    it = intent(query)
    pool = min(max(num_results * 3, 20), 60)
    per, status = await collect(query, pool, safe, image_type, size, free_only)
    fused = fuse(per)
    total_found = len(fused)
    cands = apply_filters(fused, image_type, size, min_width, min_height)
    rank(cands, it)
    cands.sort(key=lambda c: c.score, reverse=True)
    if verify_links and cands:
        n_head = min(len(cands), max(num_results * 2, 12))
        rest = cands[n_head:]  # computed BEFORE verify: dead links shrink the head
        head = await verify(cands[:n_head])
        head.sort(key=lambda c: c.score, reverse=True)
        cands = head + rest
    final = cands[:num_results]
    return {"query": query, "images": final, "sources": status, "found_before_filter": total_found,
            "seconds": round(time.monotonic() - t0, 2)}
