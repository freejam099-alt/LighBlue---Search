"""Perceptual image similarity (no ML model, no downloads): dHash + pHash + colour layout + histogram."""
import io
import os
from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = 60_000_000  # decompression-bomb guard
_N = 32
_DCT = np.array([[np.cos(np.pi * (2 * n + 1) * k / (2 * _N)) for n in range(_N)] for k in range(_N)], dtype=np.float64)


@dataclass
class Features:
    dhash: int
    phash: int
    grid: np.ndarray  # 4x4x3 colour layout
    hist: np.ndarray  # 64-bin RGB histogram
    aspect: float
    width: int
    height: int
    has_alpha: bool


def load_image(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    try:
        img.draft("RGB", (256, 256))  # fast JPEG downscale on decode
    except Exception:
        pass
    img.load()
    return img


def image_info(data: bytes) -> Tuple[int, int, str]:
    """(width, height, format) from the header only; works on truncated data."""
    img = Image.open(io.BytesIO(data))
    return img.size[0], img.size[1], (img.format or "").lower()


def _to_rgb(img: Image.Image) -> Tuple[Image.Image, bool]:
    alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
    if alpha:
        rgba = img.convert("RGBA")
        a = np.asarray(rgba.getchannel("A"))
        alpha = bool(a.min() < 250)
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg, alpha
    return img.convert("RGB"), False


def _hash_bits(bits: np.ndarray) -> int:
    v = 0
    for b in bits.flatten():
        v = (v << 1) | int(b)
    return v


def features(img: Image.Image) -> Features:
    w, h = img.size
    rgb, alpha = _to_rgb(img)
    gray9 = np.asarray(rgb.convert("L").resize((9, 8), Image.LANCZOS), dtype=np.float32)
    dh = _hash_bits(gray9[:, 1:] > gray9[:, :-1])
    g32 = np.asarray(rgb.convert("L").resize((_N, _N), Image.LANCZOS), dtype=np.float64)
    low = (_DCT @ g32 @ _DCT.T)[:8, :8]
    ph = _hash_bits(low > np.median(low.flatten()[1:]))
    grid = np.asarray(rgb.resize((4, 4), Image.BOX), dtype=np.float32) / 255.0
    q = (np.asarray(rgb.resize((64, 64), Image.BOX)) // 64).astype(np.int32)
    idx = q[..., 0] * 16 + q[..., 1] * 4 + q[..., 2]
    hist = np.bincount(idx.flatten(), minlength=64).astype(np.float32)
    hist /= hist.sum() or 1.0
    return Features(dh, ph, grid, hist, w / max(h, 1), w, h, alpha)


def features_from_bytes(data: bytes) -> Features:
    return features(load_image(data))


def _hsim(a: int, b: int) -> float:
    """Hash similarity rescaled so unrelated images (~50% equal bits) score ~0."""
    s = 1 - bin(a ^ b).count("1") / 64
    return max(0.0, (s - 0.5) * 2)


def similarity(a: Features, b: Features) -> float:
    """0..1. ~1.0 same picture (even resized/recompressed), ~0.7 close variant, <0.4 unrelated."""
    d = _hsim(a.dhash, b.dhash)
    p = _hsim(a.phash, b.phash)
    layout = max(0.0, 1 - float(np.abs(a.grid - b.grid).mean()) * 2.5)
    hist = float(np.minimum(a.hist, b.hist).sum())
    asp = min(a.aspect, b.aspect) / max(a.aspect, b.aspect, 1e-6)
    return round(0.30 * d + 0.25 * p + 0.20 * layout + 0.15 * hist + 0.10 * asp, 4)


def label(score: float) -> str:
    if score >= 0.85:
        return "hampir identik"
    if score >= 0.65:
        return "sangat mirip"
    if score >= 0.45:
        return "mirip"
    return "agak terkait"
