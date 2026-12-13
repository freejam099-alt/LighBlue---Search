"""
Multi-search engine tool for OpenSearchBatalion.
Provides comprehensive search across multiple engines with fallback support.
"""

import asyncio
import time
from datetime import datetime
from typing import Any, Dict

from fastmcp import Context

from open_search_batalion.core.search.core.multi_engines import SEARCH_BUDGET, SERP_GRACE, SERP_MAX_WAIT
from open_search_batalion.core.search.engines.bing.bing_engine import BingSearchEngine
from open_search_batalion.core.search.engines.duckduckgo.duckduckgo_engine import DuckDuckGoSearchEngine
from open_search_batalion.core.search.engines.google.google_engine import GoogleSearchEngine
from open_search_batalion.core.search.engines.wikipedia.wikipedia_engine import WikipediaSearchEngine
from open_search_batalion.core.search.engines.yahoo.yahoo_engine import YahooSearchEngine
from open_search_batalion.logging.logger import logger
from open_search_batalion.utils.markdown_formatter import format_multi_search_markdown


class MultiSearchOrchestrator:
    """Orchestrates concurrent searches across five engines (Google, Bing, DuckDuckGo, Yahoo, Wikipedia)."""

    def __init__(self):
        self.engines = {
            "google": GoogleSearchEngine(),
            "bing": BingSearchEngine(),
            "duckduckgo": DuckDuckGoSearchEngine(),
            "yahoo": YahooSearchEngine(),
            "wikipedia": WikipediaSearchEngine(),
        }
        self.engine_order = ["google", "bing", "duckduckgo", "yahoo", "wikipedia"]

    @staticmethod
    async def _wait_for_serp(tasks: Dict[str, "asyncio.Task"], t0: float) -> None:
        """Wait until the first engine with REAL results has answered, then give the others SERP_GRACE seconds.

        The old logic stopped at the first engine that merely *finished* -- so an engine failing fast
        (HTTP 403/429) cancelled every slower, healthy engine ("terlalu lambat"). Now only a non-empty
        answer starts the grace window; with no useful answer we keep waiting up to SERP_MAX_WAIT."""
        pending = set(tasks.values())
        first_ok = None
        while pending:
            now = time.monotonic()
            deadline = t0 + SERP_MAX_WAIT if first_ok is None else min(first_ok + SERP_GRACE, t0 + SERP_MAX_WAIT)
            if deadline - now <= 0:
                break
            done, pending = await asyncio.wait(pending, timeout=deadline - now, return_when=asyncio.FIRST_COMPLETED)
            if not done:
                break
            if first_ok is None and any(not t.cancelled() and t.exception() is None and t.result() for t in done):
                first_ok = time.monotonic()

    async def _serp_stage(self, query: str, num_results: int, extract_content: bool, t0: float):
        """Run every engine concurrently (SERP only). Returns (per_engine_results, status_by_engine)."""
        names = list(self.engines)
        tasks = {
            n: asyncio.create_task(
                self.engines[n].search(
                    query=query,
                    num_results=num_results,
                    extract_content=(n == "wikipedia" and extract_content),
                    follow_links=False,
                    max_depth=1,
                )
            )
            for n in names
        }
        for n in names:
            self.engines[n].last_status = ""
        await self._wait_for_serp(tasks, t0)
        per_engine: Dict[str, list] = {}
        status: Dict[str, Dict[str, Any]] = {}
        for n in names:
            t = tasks[n]
            detail = self.engines[n].last_status
            if not t.done():
                t.cancel()
                status[n] = {"status": "failed", "detail": "terlalu lambat (dilewati)"}
            elif t.cancelled():
                status[n] = {"status": "failed", "detail": "dibatalkan"}
            elif t.exception() is not None:
                status[n] = {"status": "failed", "detail": str(t.exception())[:120]}
            elif t.result():
                per_engine[n] = t.result()
                status[n] = {"status": "success", "detail": detail}
            else:
                status[n] = {"status": "no_results", "detail": detail or "0 hasil"}
        await asyncio.gather(*tasks.values(), return_exceptions=True)
        return per_engine, status

    async def search_all_engines(
        self,
        query: str,
        num_results: int = 10,
        extract_content: bool = True,
        follow_links: bool = True,
        max_depth: int = 2,
        region: str = "auto",
        time_range: str = "any",
    ) -> Dict[str, Any]:
        """Two-stage search.

        Stage 1: every engine returns its result list (SERP only) concurrently.
                 If NOTHING comes back, retry once with a simplified (keyword-only) query.
        Stage 2: results are fused (RRF), and ONLY the top `num_results` unique
                 pages are fetched -- once each, shared across engines."""
        from open_search_batalion.core.search.core.enricher import enrich_groups
        from open_search_batalion.core.search.core.fusion import reciprocal_rank_fusion
        from open_search_batalion.utils.query import _STOP_WORDS

        from open_search_batalion.utils.lang import set_ctx

        loc = set_ctx(query, region, time_range).locale  # engines read language/region/freshness from this
        logger.info(f"Starting concurrent search across {len(self.engines)} engines for: {query} [{loc.lang}/{loc.country}, {time_range}]")
        for _e in self.engines.values():
            _e.visited_urls.clear()

        t0 = time.monotonic()
        per_engine, status = await self._serp_stage(query, num_results, extract_content, t0)

        retried_query = None
        if not per_engine and (time.monotonic() - t0) < SERP_MAX_WAIT - 2.0:
            simple = " ".join(w for w in query.split() if w.lower() not in _STOP_WORDS)[:120].strip()
            if simple and simple.lower() != query.lower():
                logger.info(f"No results for {query!r}; retrying with {simple!r}")
                per2, status2 = await self._serp_stage(simple, num_results, extract_content, t0)
                if per2:
                    per_engine, status, retried_query = per2, status2, simple

        results: Dict[str, Any] = {}
        now = datetime.now().isoformat()
        for name, st in status.items():
            if st["status"] != "success":
                results[name] = {"status": st["status"], "detail": st["detail"], "count": 0,
                                 "results": [], "timestamp": now}

        groups = reciprocal_rank_fusion(per_engine)

        enriched = 0
        if extract_content and groups:
            enriched = await enrich_groups(
                groups,
                target=num_results,
                follow_links=follow_links,
                max_depth=max_depth,
                deadline=max(t0 + SEARCH_BUDGET, time.monotonic() + 2.5) - 0.4,
            )

        for name, out in per_engine.items():
            results[name] = {
                "status": "success",
                "detail": status[name]["detail"],
                "count": len(out),
                "results": [r.to_dict() for r in out],
                "timestamp": datetime.now().isoformat(),
            }

        dedup_dicts = []
        for g in groups:
            d = g[0].to_dict()
            d["found_by"] = sorted({r.engine for r in g})
            dedup_dicts.append(d)

        summary = {
            "query": query,
            "retried_query": retried_query,
            "locale": f"{loc.lang}/{loc.country}",
            "time_range": time_range,
            "engines_searched": len(self.engines),
            "successful_engines": len(per_engine),
            "total_results": len(groups),
            "results_before_dedup": sum(len(v) for v in per_engine.values()),
            "content_fetched": enriched,
            "extract_content": extract_content,
            "follow_links": follow_links,
            "max_depth": max_depth,
            "engine_status": {n: f"{st['status']}: {st['detail']}" for n, st in status.items()},
            "timestamp": datetime.now().isoformat(),
        }
        results["deduplicated"] = {
            "status": "success",
            "count": len(dedup_dicts),
            "results": dedup_dicts,
            "timestamp": datetime.now().isoformat(),
        }
        return {"summary": summary, "results": results}

    async def close_all_engines(self):
        """Close all engine sessions."""
        for engine in self.engines.values():
            try:
                await engine.close()
            except Exception as e:
                logger.debug(f"Error closing engine: {e}")


# Global orchestrator instance
_orchestrator = None


def get_orchestrator() -> MultiSearchOrchestrator:
    """Get or create the global orchestrator instance."""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = MultiSearchOrchestrator()
    return _orchestrator


async def web_search(
    query: str,
    ctx: Context,
    num_results: int = 10,
    extract_content: bool = True,
    follow_links: bool = True,
    max_depth: int = 2,
    region: str = "auto",
    time_range: str = "any",
) -> str:
    """
    Web search across multiple engines with comprehensive content extraction and caching.

    Args:
        query: Search query to execute
        num_results: Number of results per engine (default: 10)
        extract_content: Whether to extract full page content (default: True)
        follow_links: Whether to follow internal links (default: True)
        max_depth: Maximum depth for link following (default: 2)
        ctx: FastMCP context for progress reporting

    Returns:
        Comprehensive search results from multiple engines
    """
    from open_search_batalion.core.cache.cache_manager import get_cache_manager

    try:
        await ctx.info(f"🔍 Starting multi-engine search for: {query}")
        await ctx.report_progress(0.1)

        cache_key = (
            f"multi_search:{query}:{num_results}:{extract_content}:{follow_links}:{max_depth}:{region}:{time_range}"
        )

        cache_manager = get_cache_manager()
        cached_result = await cache_manager.get(cache_key)

        if cached_result:
            await ctx.info("✅ Using cached search results")
            await ctx.report_progress(1.0)
            return cached_result

        orchestrator = get_orchestrator()

        await ctx.report_progress(0.2)

        results = await orchestrator.search_all_engines(
            query=query,
            num_results=num_results,
            extract_content=extract_content,
            follow_links=follow_links,
            max_depth=max_depth,
            region=region,
            time_range=time_range,
        )

        await ctx.report_progress(0.9)

        # Auto-attach quality scores to every result across every engine
        # so the downstream agent/reader gets a trust signal for free.
        try:
            from open_search_batalion.core.quality import assess_results, summarize_quality

            union: list = []
            per_engine = results.get("results") or {}
            for engine_name, engine_data in per_engine.items():
                scored = assess_results(engine_data.get("results") or [])
                engine_data["results"] = scored
                union.extend(scored)
            if union:
                results.setdefault("summary", {})["confidence"] = summarize_quality(union)
        except Exception as e:
            logger.warning("web_search quality scoring failed: %s", e)

        # Format results
        formatted_results = format_multi_search_markdown(results)

        # Cache only real answers: an empty result (blocked engine, transient network error)
        # must not be served again for 30 minutes.
        if results.get("summary", {}).get("total_results", 0) > 0:
            await cache_manager.set(cache_key, formatted_results, ttl_seconds=1800)

        # Count successful engines
        successful_engines = results.get("summary", {}).get("successful_engines", 0)
        total_results = results.get("summary", {}).get("total_results", 0)

        await ctx.info(
            f"✅ Search completed: {total_results} total results from {successful_engines} engines"
        )
        await ctx.report_progress(1.0)

        return formatted_results

    except Exception as e:
        error_msg = f"Multi-engine search failed: {e}"
        logger.error(error_msg)
        await ctx.error(error_msg)

        return f"❌ **Error:** {error_msg}"
