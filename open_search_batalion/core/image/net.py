"""Network helpers for image work. SSRF-safe: only public http(s) hosts, size-capped, manual redirects."""
import asyncio
import ipaddress
import os
import socket
from typing import Dict, Optional, Tuple
from urllib.parse import urljoin, urlparse

import httpx

MAX_BYTES = int(os.getenv("OSB_IMAGE_MAX_BYTES", str(8_000_000)))
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
_clients: Dict[int, httpx.AsyncClient] = {}


class FetchError(Exception):
    pass


def _client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    c = _clients.get(id(loop))
    if c is None or c.is_closed:
        c = httpx.AsyncClient(
            follow_redirects=False,
            headers={"User-Agent": _UA, "Accept": "image/avif,image/webp,image/png,image/jpeg,image/*,*/*;q=0.5"},
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=50, keepalive_expiry=60),
        )
        _clients[id(loop)] = c
    return c


def _is_public_ip(ip: str) -> bool:
    a = ipaddress.ip_address(ip.split("%")[0])
    return not (a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast or a.is_unspecified)


async def assert_public_url(url: str) -> None:
    """Raise FetchError unless `url` is http(s) and every address it resolves to is public."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise FetchError("URL harus http(s)")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(p.hostname, None)
    except OSError as e:
        raise FetchError(f"DNS gagal: {e}")
    for info in infos:
        if not _is_public_ip(info[4][0]):
            raise FetchError("alamat privat/internal diblokir")


async def fetch_bytes(
    url: str,
    timeout: float = 5.0,
    max_bytes: int = MAX_BYTES,
    headers: Optional[Dict[str, str]] = None,
    partial_ok: bool = False,
    require_image: bool = True,
    max_redirects: int = 3,
) -> Tuple[bytes, str]:
    """Download `url` (public hosts only). Returns (data, content_type). Raises FetchError."""
    current = url
    for _ in range(max_redirects + 1):
        await assert_public_url(current)
        try:
            async with _client().stream("GET", current, headers=headers, timeout=httpx.Timeout(timeout, connect=min(timeout, 3.0))) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    current = urljoin(current, r.headers["location"])
                    continue
                if r.status_code not in (200, 206):
                    raise FetchError(f"HTTP {r.status_code}")
                ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if require_image and not ctype.startswith("image/") and ctype not in ("application/octet-stream", ""):
                    raise FetchError(f"bukan gambar ({ctype})")
                buf = bytearray()
                async for chunk in r.aiter_bytes():
                    buf += chunk
                    if len(buf) > max_bytes:
                        if partial_ok:
                            break
                        raise FetchError("gambar terlalu besar")
                return bytes(buf), ctype
        except FetchError:
            raise
        except (httpx.HTTPError, OSError) as e:
            raise FetchError(f"{type(e).__name__}")
    raise FetchError("terlalu banyak redirect")
