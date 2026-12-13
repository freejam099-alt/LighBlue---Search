"""image_search pipeline: query image -> candidates (reverse engines + hint search) -> visual re-rank."""
import asyncio
import base64
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional, Tuple

from open_search_batalion.core.image import sources as S
from open_search_batalion.core.image.models import ImageResult
from open_search_batalion.core.image.net import FetchError, fetch_bytes
from open_search_batalion.core.image.search import canonical_image, collect, fuse
from open_search_batalion.core.image.similarity import Features, features_from_bytes, similarity
from open_search_batalion.logging.logger import logger
from open_search_batalion.utils.query import _STOP_WORDS

_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="osb-img")
CAND_BUDGET = float(os.getenv("OSB_REVERSE_CAND_BUDGET", "4.0"))
SCORE_BUDGET = float(os.getenv("OSB_REVERSE_SCORE_BUDGET", "4.0"))
_NOISE = {"image", "img", "photo", "picture", "png", "jpg", "jpeg", "download", "original", "large", "small", "thumb",
          "thumbnail", "orig", "full", "static", "media", "images", "upload", "uploads", "file", "files", "cdn", "www"}
_ocr = None


async def features_async(data: bytes) -> Features:
    return await asyncio.get_running_loop().run_in_executor(_POOL, features_from_bytes, data)


def derive_hint(image_url: Optional[str]) -> str:
    """Meaningful words from the image file name / path (e.g. 'meta-ai-logo.png' -> 'meta ai logo')."""
    if not image_url:
        return ""
    from urllib.parse import unquote, urlparse

    path = unquote(urlparse(image_url).path)
    parts = [p for p in path.split("/") if p][-2:]
    words = []
    for part in parts:
        stem = part.rsplit(".", 1)[0]
        for w in re.split(r"[-_.+\s%]+", stem):
            wl = w.lower()
            if len(wl) >= 2 and wl.isalpha() and wl not in _NOISE and wl not in _STOP_WORDS:
                words.append(wl)
    return " ".join(dict.fromkeys(words))[:120] if len(set(words)) <= 6 else " ".join(list(dict.fromkeys(words))[:6])


def decode_base64(s: str) -> bytes:
    s = s.strip()
    if s.startswith("data:"):
        s = s.split(",", 1)[-1]
    return base64.b64decode(re.sub(r"\s+", "", s), validate=False)


def ocr_text(data: bytes) -> Tuple[str, Optional[str]]:
    """Optional OCR (EasyOCR). Heavy: only when use_ocr=True. Returns (text, error)."""
    global _ocr
    try:
        import io

        import easyocr
        import numpy as np
        from PIL import Image

        if _ocr is None:
            _ocr = easyocr.Reader(["en"], gpu=False, verbose=False)
        img = Image.open(io.BytesIO(data)).convert("RGB")
        words = _ocr.readtext(np.asarray(img), detail=0, paragraph=False)
        return " ".join(words[:8])[:120], None
    except Exception as e:
        return "", f"OCR gagal: {type(e).__name__}"


async def reverse_search(data: bytes, image_url: Optional[str], hint: str, num_results: int = 10,
                         min_similarity: float = 0.45, safe: bool = True, use_ocr: bool = False) -> Dict:
    t0 = time.monotonic()
    qfeat = await features_async(data)
    notes: List[str] = []

    hint_src = "diberikan" if hint else ""
    if not hint:
        hint = derive_hint(image_url)
        hint_src = "dari nama file" if hint else ""
    if not hint and use_ocr:
        text, err = await asyncio.get_running_loop().run_in_executor(_POOL, ocr_text, data)
        if text:
            hint, hint_src = text, "OCR"
        elif err:
            notes.append(err)

    # ---- 1. candidates
    jobs: Dict[str, "asyncio.Task"] = {}
    if image_url:
        jobs["bing_visual"] = asyncio.create_task(S.bing_visual_similar(image_url))
        jobs["yandex"] = asyncio.create_task(S.yandex_similar(image_url))
    else:
        jobs["bing_upload"] = asyncio.create_task(S.bing_visual_upload(base64.b64encode(data).decode()))
    hint_task = asyncio.create_task(collect(hint, 30, safe, "any", "any", False, CAND_BUDGET)) if hint else None
    await asyncio.wait([*jobs.values(), *([hint_task] if hint_task else [])], timeout=CAND_BUDGET)

    per: Dict[str, List[ImageResult]] = {}
    status: Dict[str, str] = {}
    for name, t in jobs.items():
        if not t.done():
            t.cancel(); status[name] = "terlalu lambat (dilewati)"
        elif t.cancelled() or t.exception() is not None:
            status[name] = f"gagal: {t.exception()}"
        else:
            res, err = t.result()
            per[name] = res
            status[name] = f"ok {len(res)}" if res else f"gagal: {err}"
    if hint_task:
        if hint_task.done() and not hint_task.cancelled() and hint_task.exception() is None:
            hp, hs = hint_task.result()
            for k, v in hp.items():
                per[f"teks:{k}"] = v
            status["pencarian_teks"] = f"'{hint}' ({hint_src}): " + ", ".join(f"{k}={v}" for k, v in hs.items())
        else:
            hint_task.cancel(); status["pencarian_teks"] = "gagal/terlalu lambat"
    await asyncio.gather(*jobs.values(), *([hint_task] if hint_task else []), return_exceptions=True)

    merged = fuse(per)
    self_key = canonical_image(image_url) if image_url else None
    cands = [c for c in merged if canonical_image(c.image_url) != self_key]
    if not cands:
        return {"images": [], "sources": status, "hint": hint, "hint_source": hint_src, "notes": notes,
                "candidates": 0, "scored": 0, "seconds": round(time.monotonic() - t0, 2)}

    # ---- 2. visual re-rank on real pixels
    cands = cands[:40]
    sem = asyncio.Semaphore(16)
    deadline = time.monotonic() + SCORE_BUDGET

    async def score(c: ImageResult):
        async with sem:
            left = deadline - time.monotonic()
            if left < 0.4:
                return
            try:
                url = c.thumbnail_url or c.image_url
                buf, _ = await fetch_bytes(url, timeout=min(3.5, left), max_bytes=1_500_000,
                                           headers={"Referer": c.source_url} if c.source_url else None)
                f = await features_async(buf)
                c.similarity = similarity(qfeat, f)
            except Exception:
                if c.thumbnail_url and c.thumbnail_url != c.image_url:
                    try:
                        buf, _ = await fetch_bytes(c.image_url, timeout=min(3.0, max(0.4, deadline - time.monotonic())), max_bytes=3_000_000)
                        c.similarity = similarity(qfeat, await features_async(buf))
                    except Exception:
                        pass

    tasks = [asyncio.create_task(score(c)) for c in cands]
    await asyncio.wait(tasks, timeout=SCORE_BUDGET + 0.5)
    for t in tasks:
        if not t.done():
            t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    scored = [c for c in cands if c.similarity is not None]
    scored.sort(key=lambda c: c.similarity, reverse=True)
    kept = [c for c in scored if c.similarity >= min_similarity][:num_results]
    return {"images": kept, "sources": status, "hint": hint, "hint_source": hint_src, "notes": notes,
            "candidates": len(cands), "scored": len(scored), "below_threshold": len(scored) - len(kept),
            "query_image": {"width": qfeat.width, "height": qfeat.height, "transparent": qfeat.has_alpha},
            "seconds": round(time.monotonic() - t0, 2)}
