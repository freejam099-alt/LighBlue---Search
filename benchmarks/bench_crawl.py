import asyncio, sys, time, importlib, hashlib, math, os
os.environ.setdefault("LOG_LEVEL", "WARNING")
PKG = sys.argv[1]; DEPTH = int(sys.argv[2]); PAGES = int(sys.argv[3])
def u01(*p): return int(hashlib.md5("|".join(map(str,p)).encode()).hexdigest()[:8],16)/0xFFFFFFFF
def html(url):
    links = "".join(f"<a href='https://site.example/{abs(hash((url,i)))%400}'>l{i}</a>" for i in range(12))
    return "<html><head><title>T</title></head><body><main>" + ("<p>lorem ipsum dolor sit amet</p>"*300) + links + "</main></body></html>"
async def get_lat(url):
    u = u01("c", url)
    if u < 0.04: return None
    return 0.25 + 0.5*u if u > 0.1 else 2.0 + 3*u
import httpx
class FakeResp:
    def __init__(s, url): s.text = html(url); s.status_code = 200; s.headers = {"content-type":"text/html"}; s.encoding="utf-8"
    def raise_for_status(s): pass
class FakeClient:
    def __init__(s, *a, **k): pass
    async def __aenter__(s): return s
    async def __aexit__(s, *a): pass
    async def get(s, url, **k):
        lat = await get_lat(str(url))
        if lat is None: await asyncio.sleep(k.get("timeout", 4)); raise httpx.ReadTimeout("t")
        await asyncio.sleep(lat); return FakeResp(str(url))
httpx.AsyncClient = FakeClient
mod = importlib.import_module(f"{PKG}.core.traverse.core")
ff = None
try:
    ff = importlib.import_module(f"{PKG}.utils.fast_fetch")
    async def fake_http(url, timeout=4.0, *a, **k):
        lat = await get_lat(url)
        if lat is None: await asyncio.sleep(timeout); raise TimeoutError("t")
        await asyncio.sleep(lat); return 200, html(url)
    ff._http_get = fake_http
except ModuleNotFoundError: pass
async def main():
    t = time.perf_counter(); tr = mod.WebsiteTraverser()
    try:
        pages = await asyncio.wait_for(tr.traverse_website("https://site.example/", max_depth=DEPTH, max_pages=PAGES), 120)
        n = len(pages)
    except asyncio.TimeoutError:
        n = f"TIMEOUT(120s) partial={len(tr.pages)}"
    print(f"CRAWL pkg={PKG} depth={DEPTH} max_pages={PAGES} -> pages={n} in {time.perf_counter()-t:.1f}s")
asyncio.run(main())
