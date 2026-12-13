"""Offline tests for search_image / image_search (synthetic network + synthetic images)."""
import base64
import io
import random

import pytest
from fastmcp import Client
from PIL import Image, ImageDraw

from open_search_batalion.core.image import net, reverse, search as isearch, sources as S
from open_search_batalion.core.image.models import ImageResult
from open_search_batalion.core.image.net import FetchError, assert_public_url
from open_search_batalion.core.image.similarity import features, similarity


def make(seed, size=(400, 300)):
    r = random.Random(seed)
    im = Image.new("RGB", size, (r.randint(0, 255), r.randint(0, 255), r.randint(0, 255)))
    d = ImageDraw.Draw(im)
    for _ in range(8):
        x, y = r.randint(0, 350), r.randint(0, 250)
        d.ellipse((x, y, x + r.randint(30, 150), y + r.randint(30, 150)), fill=tuple(r.randint(0, 255) for _ in range(3)))
    return im


def enc(im, fmt="PNG", **kw):
    b = io.BytesIO(); im.save(b, fmt, **kw); return b.getvalue()


LOGO = make(7)
FILES = {  # url -> bytes served by the fake network
    "https://cdn.a.test/logo-big.png": enc(LOGO),
    "https://cdn.a.test/logo-thumb.png": enc(LOGO.resize((160, 120))),
    "https://cdn.b.test/logo.jpg": enc(LOGO, "JPEG", quality=35),
    "https://cdn.b.test/logo-t.jpg": enc(LOGO.resize((200, 150)), "JPEG", quality=35),
    "https://cdn.c.test/other.png": enc(make(99)),
    "https://cdn.c.test/other-t.png": enc(make(99).resize((160, 120))),
}
DEAD = {"https://cdn.d.test/gone.png": "HTTP 404", "https://cdn.e.test/hot.png": "HTTP 403"}


async def fake_fetch(url, timeout=5.0, max_bytes=0, headers=None, partial_ok=False, require_image=True, max_redirects=3):
    if url in DEAD:
        raise FetchError(DEAD[url])
    if url in FILES:
        return FILES[url], "image/png"
    raise FetchError("HTTP 404")


def R(title, url, thumb="", src="", engine="Bing", w=0, h=0):
    return ImageResult(title=title, image_url=url, thumbnail_url=thumb, source_url=src, width=w, height=h,
                       ext=S.ext_of(url), engine=engine)


@pytest.fixture(autouse=True)
def fake_net(monkeypatch):
    async def bing(q, n, safe=True, image_type="any", size="any"):
        return [R("Official Meta AI logo", "https://cdn.a.test/logo-big.png", "https://cdn.a.test/logo-thumb.png", "https://about.meta.com/brand", w=1200, h=900),
                R("Random cat", "https://cdn.c.test/other.png", "https://cdn.c.test/other-t.png", "https://cats.test/x", w=800, h=600),
                R("Meta AI logo dead", "https://cdn.d.test/gone.png", src="https://x.test/d", w=500, h=500),
                R("Meta AI logo hotlink", "https://cdn.e.test/hot.png", src="https://x.test/e", w=500, h=500)], None

    async def ddg(q, n, safe=True):
        return [R("Meta AI logo jpg", "https://cdn.b.test/logo.jpg", "https://cdn.b.test/logo-t.jpg", "https://blog.test/meta", "DuckDuckGo", 600, 450),
                R("Meta AI official logo", "https://cdn.a.test/logo-big.png", "https://cdn.a.test/logo-thumb.png", "https://about.meta.com/brand", "DuckDuckGo", 1200, 900)], None

    async def none(q, n, safe=True):
        return [], "HTTP 429"

    monkeypatch.setattr(S, "bing_images", bing)
    monkeypatch.setattr(S, "ddg_images", ddg)
    monkeypatch.setattr(S, "openverse_images", none)
    monkeypatch.setattr(S, "commons_images", none)

    async def bing_visual(url): return [R("similar", "https://cdn.b.test/logo.jpg", "https://cdn.b.test/logo-t.jpg", "https://blog.test/meta", "Bing Visual")], None
    async def yandex(url): return [], "captcha Yandex"
    monkeypatch.setattr(S, "bing_visual_similar", bing_visual)
    monkeypatch.setattr(S, "yandex_similar", yandex)
    for mod in (net, isearch, reverse):
        monkeypatch.setattr(mod, "fetch_bytes", fake_fetch)


# ------------------------------------------------------------ unit tests
def test_similarity_separates_variants_from_unrelated():
    base = features(LOGO)
    same = similarity(base, features(LOGO.resize((100, 75))))
    jpg = similarity(base, features(Image.open(io.BytesIO(enc(LOGO, "JPEG", quality=30)))))
    other = [similarity(base, features(make(s))) for s in range(100, 125)]
    assert same > 0.95 and jpg > 0.9 and max(other) < 0.45


@pytest.mark.parametrize("host,ok", [("http://127.0.0.1/x.png", False), ("http://localhost/x.png", False),
                                     ("http://169.254.169.254/latest", False), ("http://10.0.0.5/a", False),
                                     ("ftp://example.com/a.png", False), ("file:///etc/passwd", False)])
@pytest.mark.asyncio
async def test_ssrf_guard_blocks_internal_targets(host, ok):
    with pytest.raises(FetchError):
        await assert_public_url(host)


def test_parse_bing_images_fixture():
    from open_search_batalion.utils.serp import SerpPage
    html = ('<div class="imgpt"><div class="img_cont"><a class="iusc" m=\'{"murl":"https://i.test/a.png","turl":"https://t.test/a",'
            '"purl":"https://p.test/a","t":"A \ue000logo\ue001"}\'></a></div><div class="img_info hide"><span class="nowrap">1200 x 800 · png</span></div></div>')
    r = S.parse_bing_images(SerpPage(200, f"<html><body>{html}</body></html>"))
    assert len(r) == 1 and r[0].image_url == "https://i.test/a.png" and (r[0].width, r[0].height) == (1200, 800)
    assert r[0].title == "A logo" and r[0].ext == "png"


def test_parse_json_sources():
    assert S.parse_ddg_images({"results": [{"image": "https://i/a.jpg", "thumbnail": "t", "title": "x", "url": "p", "width": 10, "height": 5}]})[0].width == 10
    ov = S.parse_openverse({"results": [{"url": "https://i/a.png", "thumbnail": "t", "title": "T", "license": "by", "license_version": "4.0", "creator": "Bob", "filetype": "png"}]})
    assert ov[0].license == "CC BY 4.0" and ov[0].creator == "Bob"
    cm = S.parse_commons({"query": {"pages": {"1": {"title": "File:Meta_logo.png", "index": 1, "imageinfo": [{"url": "https://u/x.png", "thumburl": "https://u/t.png", "width": 5, "height": 5, "mime": "image/png", "descriptionurl": "https://d", "extmetadata": {"LicenseShortName": {"value": "CC0"}}}]}}}})
    assert cm[0].title == "Meta logo" and cm[0].license == "CC0"


def test_derive_hint_and_base64():
    assert reverse.derive_hint("https://x.com/static/Meta-AI_logo-2024.png") == "meta ai logo"
    assert reverse.derive_hint("https://a.b/img/9f8e7d6c5b.jpg") == ""
    assert reverse.derive_hint("https://r.test/topics/python/python.png") == "python"
    assert reverse.decode_base64("data:image/png;base64," + base64.b64encode(b"abc").decode()) == b"abc"


# ------------------------------------------------------------ pipeline tests
@pytest.mark.asyncio
async def test_search_images_ranks_drops_dead_and_dedupes():
    res = await isearch.search_images("Meta AI official logo PNG", num_results=5)
    urls = [c.image_url for c in res["images"]]
    assert urls[0] == "https://cdn.a.test/logo-big.png"          # found by 2 engines + official domain
    assert len(urls) == len(set(urls))                           # deduped across engines
    assert "https://cdn.d.test/gone.png" not in urls             # 404 dropped
    assert "https://cdn.e.test/hot.png" in urls                  # hotlink-blocked kept
    assert res["images"][0].engines == ["Bing", "DuckDuckGo"]
    assert res["sources"]["openverse"].startswith("gagal")


@pytest.mark.asyncio
async def test_search_images_png_filter():
    res = await isearch.search_images("Meta AI logo", num_results=10, image_type="png")
    assert all(c.ext in ("png", "") for c in res["images"])
    assert "https://cdn.b.test/logo.jpg" not in [c.image_url for c in res["images"]]


@pytest.mark.asyncio
async def test_reverse_search_puts_same_picture_first():
    data = FILES["https://cdn.a.test/logo-big.png"]
    res = await reverse.reverse_search(data, "https://x.test/uploads/meta-ai-logo.png", "", num_results=5)
    urls = [c.image_url for c in res["images"]]
    assert res["hint"] == "meta ai logo"
    assert "https://cdn.c.test/other.png" not in urls            # unrelated picture filtered out by pixel similarity
    assert urls and res["images"][0].similarity > 0.85
    assert {"https://cdn.a.test/logo-big.png", "https://cdn.b.test/logo.jpg"} <= set(urls)


# ------------------------------------------------------------ MCP end-to-end
@pytest.mark.asyncio
async def test_tools_registered_and_callable_over_mcp():
    from open_search_batalion.server import app

    async with Client(app) as c:
        names = {t.name for t in await c.list_tools()}
        assert {"search_image", "image_search", "web_search"} <= names
        r = await c.call_tool("search_image", {"query": "Meta AI official logo PNG", "num_results": 3})
        txt = r.content[0].text
        assert "Image URL" in txt and "cdn.a.test/logo-big.png" in txt
        b64 = base64.b64encode(FILES["https://cdn.a.test/logo-big.png"]).decode()
        r2 = await c.call_tool("image_search", {"image_base64": b64, "description": "Meta AI logo", "num_results": 5})
        t2 = r2.content[0].text
        assert "%" in t2 and "cdn.a.test/logo-big.png" in t2 and "other.png" not in t2
        r3 = await c.call_tool("image_search", {}, raise_on_error=False)
        assert "berikan salah satu" in r3.content[0].text
        r4 = await c.call_tool("image_search", {"image_path": "/etc/passwd"}, raise_on_error=False)
        assert "dinonaktifkan" in r4.content[0].text
        r5 = await c.call_tool("image_search", {"image_url": "http://127.0.0.1/x.png"}, raise_on_error=False)
        assert "Error" in r5.content[0].text
