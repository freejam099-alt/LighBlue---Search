"""Wikipedia via the MediaWiki API -- uses a descriptive User-Agent (Wikimedia answers generic/browser UAs
with HTTP 429), the wiki in the query's language (id.wikipedia.org for Indonesian), and ONE batched extract call."""
import os
from datetime import datetime
from typing import Dict, List

from open_search_batalion.logging.logger import logger
from open_search_batalion.utils.lang import get_ctx
from open_search_batalion.utils.serp import get_json

from ...core.multi_engines import BaseSearchEngine, MultiSearchResult

_CONTACT = os.getenv("OSB_CONTACT_EMAIL", "")
UA = f"OpenSearchBatalion/1.0 (https://github.com/YOUR_GITHUB_USER/open-search-batalion; {_CONTACT or 'no-contact'}) httpx"


class WikipediaSearchEngine(BaseSearchEngine):
    def __init__(self):
        super().__init__("Wikipedia", "https://en.wikipedia.org")

    def _api(self, query: str) -> str:
        return f"https://{get_ctx(query).locale.wiki}.wikipedia.org/w/api.php"

    async def search(self, query: str, num_results: int = 10, extract_content: bool = True,
                     follow_links: bool = True, max_depth: int = 2) -> List[MultiSearchResult]:
        api = self._api(query)
        hdr = {"User-Agent": UA, "Api-User-Agent": UA}
        data, err = await get_json(api, params={"action": "query", "list": "search", "srsearch": query,
                                                "srlimit": min(num_results, 20), "format": "json", "utf8": 1},
                                   headers=hdr, timeout=6)
        if data is None:
            self.last_status = f"gagal: {err}"
            return []
        items = (data.get("query") or {}).get("search", [])[:num_results]
        extracts: Dict[str, str] = {}
        if extract_content and items:
            ids = "|".join(str(i["pageid"]) for i in items[:20] if i.get("pageid"))
            d2, _ = await get_json(api, params={"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
                                                "exlimit": "max", "pageids": ids, "format": "json"}, headers=hdr, timeout=6)
            for pid, pg in ((d2 or {}).get("query", {}).get("pages", {}) or {}).items():
                ext = pg.get("extract", "")
                if ext:
                    extracts[str(pid)] = ext[:500] + ("..." if len(ext) > 500 else "")
        base = api.replace("/w/api.php", "")
        results = []
        for i, it in enumerate(items):
            title = it.get("title", "")
            snippet = self._clean_text((it.get("snippet", "") or "").replace('<span class="searchmatch">', "").replace("</span>", ""))
            results.append(MultiSearchResult(title=title, url=f"{base}/wiki/{title.replace(' ', '_')}",
                                             description=extracts.get(str(it.get("pageid")), snippet), engine=self.name,
                                             position=i + 1, timestamp=datetime.now().isoformat()))
        self.last_status = f"{len(results)} hasil ({get_ctx(query).locale.wiki}.wikipedia)" if results else "0 hasil"
        return results
