"""Simulated-network benchmark for web_search. No internet needed.
Latency model is deterministic per URL so every revision faces identical conditions."""
import asyncio, sys, time, hashlib, random, re, json, importlib, math, os, statistics
os.environ.setdefault("LOG_LEVEL", "WARNING")
PKG, N, Q = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
RID = str(int(time.time()))
LS = float(os.environ.get("LS", "1"))
def u01(*parts):
    return int(hashlib.md5("|".join(map(str, parts)).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
def page_latency(url):
    u = u01("page", url.split("?")[0])
    if u < 0.04: return None                      # hangs until client timeout
    if u < 0.16: return 2.5 + 5.5 * u01("slow", url)   # slow tail 2.5-8s
    return min(2.0, max(0.15, 0.45 * math.exp(0.6 * (u01("n1", url) + u01("n2", url) + u01("n3", url) - 1.5) * 1.7)))
SIZES = [30, 60, 100, 140, 180, 220]
def make_tpl(kb):
    p = "".join(f"<p>{'lorem ipsum dolor sit amet consectetur ' * 6}</p><a href='/p{i}'>l{i}</a>" for i in range(int(kb * 1024 / 290)))
    return ("<html><head><title>T</title><script>" + "var a=1;" * 500 + "</script></head><body><nav>" + "<a href=/n>n</a>" * 40 +
            "</nav><main>" + p + "</main><footer>f</footer></body></html>")
TPL = [make_tpl(k) for k in SIZES]
def page_html(url):
    host = url.split("/")[2]
    return TPL[int(u01("size", url) * len(TPL))].replace("href='/", f"href='https://{host}/")
class R:
    def __init__(s, status, text="", js=None): s.status, s.text, s._js = status, text, js; s.body = text.encode()
    def json(s): return s._js
calls = {"n": 0, "wiki": 0}
async def _serve(url, timeout, params=None):
    calls["n"] += 1
    if "wikipedia.org/w/api.php" in url:
        calls["wiki"] += 1
        await asyncio.sleep(0.35)
        if params and "pageids" in params:
            ids = str(params["pageids"]).split("|")
            return R(200, js={"query": {"pages": {i: {"extract": "wiki extract " * 30} for i in ids}}})
        q = params["srsearch"]
        return R(200, js={"query": {"search": [{"title": f"Wiki {q} {i}", "pageid": 1000 + i, "snippet": "s"} for i in range(int(params["srlimit"]))]}})
    lat = page_latency(url)
    if lat is None or lat > timeout:
        await asyncio.sleep(timeout); raise TimeoutError("timeout")
    await asyncio.sleep(lat * LS)
    return R(200, page_html(url))
from scrapling.fetchers import AsyncFetcher
async def fake_get(url, **kw): return await _serve(str(url), kw.get("timeout", 30), kw.get("params"))
AsyncFetcher.get = staticmethod(fake_get)
ff = None
try:
    ff = importlib.import_module(f"{PKG}.utils.fast_fetch")
    async def fake_http(url, timeout=6.0, *a, **k):
        r = await _serve(url, timeout); return r.status, r.text
    ff._http_get = fake_http
except ModuleNotFoundError:
    pass
ms = importlib.import_module(f"{PKG}.core.search.core.multi_engines")
def pool(seed):
    return [f"https://h{k % 25}.example/{seed}/a{k}" for k in range(40)]
ENG_LAT = {"Bing": (0.5, 1.0), "DuckDuckGo": (0.6, 1.5), "Yahoo": (0.6, 1.4), "Google": (0.5, 1.3)}
def patch_engine(modname, cls):
    mod = importlib.import_module(f"{PKG}.core.search.engines.{modname}")
    C = getattr(mod, cls)
    async def _search_html(self, query, num_results):
        seed = re.search(r"bench-(\d+)", query).group(1)
        lo, hi = ENG_LAT[self.name]
        await asyncio.sleep((lo + (hi - lo) * u01("serp", self.name, seed)) * LS)
        rnd = random.Random(f"{self.name}{seed}"); urls = pool(seed); rnd.shuffle(urls)
        return [ms.MultiSearchResult(title=f"{query} result {i}", url=u, description="d " * 20, engine=self.name, position=i + 1, timestamp="t")
                for i, u in enumerate(urls[:num_results])]
    C._search_html = _search_html
patch_engine("bing.bing_engine", "BingSearchEngine"); patch_engine("duckduckgo.duckduckgo_engine", "DuckDuckGoSearchEngine")
patch_engine("yahoo.yahoo_engine", "YahooSearchEngine"); patch_engine("google.google_engine", "GoogleSearchEngine")
ts = importlib.import_module(f"{PKG}.tools.multi_search")
captured = {}
_orig = ts.MultiSearchOrchestrator.search_all_engines
async def wrapped(self, *a, **k):
    r = await _orig(self, *a, **k); captured["r"] = r; return r
ts.MultiSearchOrchestrator.search_all_engines = wrapped
class Ctx:
    async def info(self, *a, **k): pass
    async def error(self, *a, **k): pass
    async def report_progress(self, *a, **k): pass
async def main():
    times, fetches, cov, uniq = [], [], [], []
    for i in range(Q):
        calls["n"] = 0
        q = f"bench-{i} run{RID}"
        t = time.perf_counter()
        try:
            await asyncio.wait_for(ts.web_search(query=q, ctx=Ctx(), num_results=N, extract_content=True, follow_links=True, max_depth=2), 240)
            dt = time.perf_counter() - t
        except asyncio.TimeoutError:
            dt = 240.0
        times.append(dt); fetches.append(calls["n"])
        d = (captured.get("r") or {}).get("results", {}).get("deduplicated", {}).get("results", [])
        uniq.append(len(d)); cov.append(sum(1 for x in d if x.get("full_content")))
    s = sorted(times)
    print(f"RESULT pkg={PKG} N={N} | p50={statistics.median(times):.1f}s max={max(times):.1f}s all={[round(x,1) for x in times]} | fetches/q={statistics.mean(fetches):.0f} | unique_results={statistics.mean(uniq):.0f} with_content={statistics.mean(cov):.0f}")
asyncio.run(main())
