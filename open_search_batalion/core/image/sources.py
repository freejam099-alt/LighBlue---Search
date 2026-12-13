"""Image sources. Each returns (list[ImageResult], error_or_None). Never raises."""
import html as _html
import json
import re
from typing import List, Optional, Tuple
from urllib.parse import urlparse

from open_search_batalion.core.image.models import ImageResult
from open_search_batalion.logging.logger import logger
from open_search_batalion.utils.serp import get_json, serp_get

_EXT_RE = re.compile(r"\.(png|jpe?g|gif|webp|svg|avif|bmp)(?:$|[?#])", re.I)
_MARK = re.compile("[\ue000\ue001]")
Result = Tuple[List[ImageResult], Optional[str]]


def ext_of(url: str, mime: str = "") -> str:
    m = _EXT_RE.search(url or "")
    if m:
        e = m.group(1).lower()
        return "jpg" if e == "jpeg" else e
    if mime.startswith("image/"):
        e = mime.split("/")[1].split("+")[0].lower()
        return "jpg" if e == "jpeg" else e
    return ""


def _clean(t: str) -> str:
    return " ".join(_MARK.sub("", _html.unescape(t or "")).split())


# ------------------------------------------------------------------ Bing Images
_BING_QFT = {
    "photo": "+filterui:photo-photo", "clipart": "+filterui:photo-clipart", "line_drawing": "+filterui:photo-linedrawing",
    "gif": "+filterui:photo-animatedgif", "transparent": "+filterui:photo-transparent",
    "large": "+filterui:imagesize-large", "medium": "+filterui:imagesize-medium",
    "small": "+filterui:imagesize-small", "wallpaper": "+filterui:imagesize-wallpaper",
}


def parse_bing_images(page) -> List[ImageResult]:
    out: List[ImageResult] = []
    boxes = page.css("div.imgpt")
    pairs = []
    if boxes:
        for b in boxes:
            a = b.css("a.iusc")
            if a:
                info = b.css("div.img_info span.nowrap")
                pairs.append((a[0], info[0].text if info else ""))
    else:
        pairs = [(a, "") for a in page.css("a.iusc")]
    for i, (a, info) in enumerate(pairs):
        try:
            data = json.loads(a.attrib.get("m", "{}"))
        except Exception:
            continue
        url = data.get("murl")
        if not url:
            continue
        w = h = 0
        m = re.search(r"(\d+)\s*[x×]\s*(\d+)", info or "")
        if m:
            w, h = int(m.group(1)), int(m.group(2))
        out.append(ImageResult(title=_clean(data.get("t", "")), image_url=url, thumbnail_url=data.get("turl", ""),
                               source_url=data.get("purl", ""), width=w, height=h, ext=ext_of(url),
                               engine="Bing", position=i + 1))
    return out


async def bing_images(query: str, n: int, safe: bool = True, image_type: str = "any", size: str = "any") -> Result:
    qft = "".join(_BING_QFT.get(k, "") for k in (image_type, size))
    params = {"q": query, "form": "HDRSC3", "first": 1, "count": min(max(n, 10), 35), "mkt": "en-US", "setlang": "en",
              "adlt": "strict" if safe else "off"}
    if qft:
        params["qft"] = qft
    page, err = await serp_get("https://www.bing.com/images/async", params=params, timeout=5)
    if page is None:  # the async endpoint is sometimes gated: try the full page
        page, err = await serp_get("https://www.bing.com/images/search", params=params, timeout=5)
    if page is None:
        return [], err
    res = parse_bing_images(page)
    return res, None if res else f"HTTP 200 tapi 0 gambar terbaca ({len(page.text or '')} byte, kemungkinan captcha/layout berubah)"


# ------------------------------------------------------------- DuckDuckGo Images
def parse_ddg_images(data: dict) -> List[ImageResult]:
    out = []
    for i, r in enumerate(data.get("results", [])):
        url = r.get("image")
        if not url:
            continue
        out.append(ImageResult(title=_clean(r.get("title", "")), image_url=url, thumbnail_url=r.get("thumbnail", ""),
                               source_url=r.get("url", ""), width=int(r.get("width") or 0), height=int(r.get("height") or 0),
                               ext=ext_of(url), engine="DuckDuckGo", position=i + 1))
    return out


async def ddg_images(query: str, n: int, safe: bool = True) -> Result:
    page, err = await serp_get("https://duckduckgo.com/", params={"q": query, "iax": "images", "ia": "images"}, timeout=4)
    if page is None:
        return [], err
    m = re.search(r"vqd=[\"']?([\d-]+)", page.text or "")
    if not m:
        return [], "token vqd tidak ditemukan (kemungkinan diblokir)"
    data, err = await get_json(
        "https://duckduckgo.com/i.js",
        params={"l": "us-en", "o": "json", "q": query, "vqd": m.group(1), "f": ",,,,,", "p": "1" if safe else "-1"},
        headers={"Referer": "https://duckduckgo.com/"}, timeout=5,
    )
    if data is None:
        return [], err
    res = parse_ddg_images(data)
    return res, None if res else "0 gambar"


# --------------------------------------------------------------------- Openverse
def parse_openverse(data: dict) -> List[ImageResult]:
    out = []
    for i, r in enumerate(data.get("results", [])):
        url = r.get("url")
        if not url:
            continue
        lic = f"CC {str(r.get('license', '')).upper()} {r.get('license_version', '')}".strip()
        out.append(ImageResult(title=_clean(r.get("title", "")), image_url=url, thumbnail_url=r.get("thumbnail", ""),
                               source_url=r.get("foreign_landing_url", ""), width=int(r.get("width") or 0),
                               height=int(r.get("height") or 0), ext=ext_of(url, "image/" + str(r.get("filetype", ""))),
                               engine="Openverse", position=i + 1, license=lic, creator=r.get("creator") or ""))
    return out


async def openverse_images(query: str, n: int, safe: bool = True) -> Result:
    data, err = await get_json("https://api.openverse.org/v1/images/",
                               params={"q": query, "page_size": min(max(n, 10), 30), "mature": "false" if safe else "true"}, timeout=5)
    if data is None:
        return [], err
    res = parse_openverse(data)
    return res, None if res else "0 gambar"


# --------------------------------------------------------------- Wikimedia Commons
def parse_commons(data: dict) -> List[ImageResult]:
    out = []
    pages = (data.get("query") or {}).get("pages") or {}
    for i, p in enumerate(sorted(pages.values(), key=lambda x: x.get("index", 0))):
        info = (p.get("imageinfo") or [{}])[0]
        url = info.get("url")
        if not url or not str(info.get("mime", "")).startswith("image/"):
            continue
        meta = info.get("extmetadata") or {}
        title = re.sub(r"^File:|\.\w+$", "", p.get("title", "")).replace("_", " ")
        out.append(ImageResult(title=_clean(title), image_url=url, thumbnail_url=info.get("thumburl", ""),
                               source_url=info.get("descriptionurl", ""), width=int(info.get("width") or 0),
                               height=int(info.get("height") or 0), ext=ext_of(url, info.get("mime", "")),
                               engine="Wikimedia Commons", position=i + 1,
                               license=(meta.get("LicenseShortName") or {}).get("value", ""),
                               creator=_clean(re.sub("<[^>]+>", "", (meta.get("Artist") or {}).get("value", "")))[:60]))
    return out


async def commons_images(query: str, n: int, safe: bool = True) -> Result:
    data, err = await get_json("https://commons.wikimedia.org/w/api.php", params={
        "action": "query", "generator": "search", "gsrsearch": f"filetype:bitmap|drawing {query}", "gsrnamespace": 6,
        "gsrlimit": min(max(n, 10), 30), "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": 320, "format": "json", "formatversion": 2}, timeout=5)
    if data is None:
        return [], err
    # formatversion=2 returns a list; normalise to dict for the parser
    pages = (data.get("query") or {}).get("pages")
    if isinstance(pages, list):
        data = {"query": {"pages": {str(i): p for i, p in enumerate(pages)}}}
    res = parse_commons(data)
    return res, None if res else "0 gambar"


# ------------------------------------------------------- reverse-image sources (by URL)
async def bing_visual_similar(image_url: str) -> Result:
    """Bing 'visually similar images' page for a public image URL (best effort)."""
    page, err = await serp_get("https://www.bing.com/images/search", params={
        "view": "detailv2", "iss": "sbi", "form": "SBIVSP", "sbisrc": "UrlPaste", "q": f"imgurl:{image_url}", "idpbck": 1,
        "mkt": "en-US", "setlang": "en"}, timeout=6)
    if page is None:
        return [], err
    res = parse_bing_images(page)
    for r in res:
        r.engine = "Bing Visual"
    return res, None if res else "0 gambar terbaca (halaman mungkin JS/captcha)"


async def yandex_similar(image_url: str) -> Result:
    """Yandex reverse image search by URL (best effort, often captcha for datacenter IPs)."""
    page, err = await serp_get("https://yandex.com/images/search", params={"rpt": "imageview", "url": image_url}, timeout=6)
    if page is None:
        return [], err
    text = page.text or ""
    if "captcha" in text.lower() and "showcaptcha" in text.lower():
        return [], "captcha Yandex"
    out: List[ImageResult] = []
    seen = set()
    for m in re.finditer(r'"(?:origUrl|img_href|url)"\s*:\s*"(https?:[^"]+?\.(?:jpe?g|png|webp|gif))"', text.replace("\\/", "/"), re.I):
        u = _html.unescape(m.group(1))
        host = urlparse(u).netloc
        if u in seen or "yandex" in host:
            continue
        seen.add(u)
        out.append(ImageResult(title="", image_url=u, ext=ext_of(u), engine="Yandex", position=len(out) + 1))
        if len(out) >= 30:
            break
    return out, None if out else "0 gambar terbaca"


async def bing_visual_upload(data_b64: str) -> Result:
    """Bing visual search with an uploaded image (best effort, experimental)."""
    import httpx

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=8, headers={"User-Agent": "Mozilla/5.0"}) as c:
            r = await c.post("https://www.bing.com/images/search?view=detailv2&iss=sbiupload&form=SBIHMP",
                             files={"imageBin": (None, data_b64)})
        if r.status_code != 200:
            return [], f"HTTP {r.status_code}"
        from open_search_batalion.utils.serp import SerpPage

        res = parse_bing_images(SerpPage(200, r.text))
        for x in res:
            x.engine = "Bing Visual"
        return res, None if res else "0 gambar terbaca"
    except Exception as e:
        return [], f"{type(e).__name__}"
