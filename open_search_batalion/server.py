#!/usr/bin/env python3
"""
OpenSearchBatalion Server - Advanced Web Research and Content Discovery
"""

import os

from fastmcp import FastMCP

from open_search_batalion.logging.logger import logger
from open_search_batalion.middleware import register_middleware
from open_search_batalion.middleware.cors_validation import CORSOriginValidationMiddleware
from open_search_batalion.middleware.middleware import start_background_tasks
from open_search_batalion.middleware.null_id_validation import NullIdValidationMiddleware
from open_search_batalion.prompts import register_prompts
from open_search_batalion.routes.routes import register_custom_routes
from open_search_batalion.tools.analysis import register_analysis_tools
from open_search_batalion.tools.github_tool import register_github_tools
from open_search_batalion.tools.image import register_image_tools
from open_search_batalion.tools.news import register_news_tools
from open_search_batalion.tools.pdf_tool import register_pdf_tools
from open_search_batalion.tools.scientific import register_scientific_tools
from open_search_batalion.tools.search import register_search_tools
from open_search_batalion.tools.social_media import register_social_media_tools
from open_search_batalion.tools.traversal import register_traversal_tools

# Environment-based configuration
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
PORT = int(os.getenv("PORT", "8000"))
MCP_PATH = os.getenv("OSB_MCP_PATH", "/batalion/mcp")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# Comprehensive server instructions
SERVER_INSTRUCTIONS = """
Deterministic research and content-discovery MCP server. No LLM is run
inside the server itself — every tool returns structured, auditable
output that the caller's model (or a human) can reason over.

🎯 CORE PURPOSE:
Fan out across dozens of keyless data sources — web search, social
communities, news, GitHub, academic papers, datasets, PDFs — and
return results with per-item quality scores plus an aggregate
confidence signal so callers can calibrate trust rather than treating
all results as equal.

🛠️  AVAILABLE TOOLS (9):

Search (every result auto-annotated with a `quality` block + an
aggregate `confidence` summary — high / medium / low):
- web_search: Google + Bing + DuckDuckGo + Yahoo + Wikipedia (no auth)
- social_search: Reddit, Hacker News, Dev.to, Product Hunt, Medium,
                 Stack Overflow, Bluesky, Lobste.rs, Lemmy (no auth)
- news_aggregation: Google News, Bing News, Guardian, GDELT, DuckDuckGo
                    News, with a `time_range` freshness filter (no auth)
- github_search: GitHub repositories via the public search API
- search_image: text -> images (direct URLs, size, license). image_search: image -> similar images (pass image_url + description).
- scientific_research: OpenAlex, CrossRef, arXiv, PubMed, Europe PMC for
                       papers; Kaggle, HuggingFace, Zenodo, Harvard
                       Dataverse for datasets (no auth)
- map_website: Structured website crawling (research / docs / map modes)

Content + Synthesis (operation-dispatched tools with Literal enums):
- content_operations: Pick `operation`:
    retrieve / stream / analyze / extract  (URL or content transforms)
    score                                  (rate a list of URLs)
    find_conflicts                         (numeric / date / polarity
                                            disagreements across URLs)
- research_topic: Pick `mode`:
    topic    (open-ended search + fetch + extract)
    entity   (unified cross-source profile of a named entity, fanning
              out across web + news + github + social + academic)
- document_analysis: PDF, DOCX, text, images (OCR) — up to 50MB.

📋 USAGE PATTERNS:

1. Quick search: web_search → content_operations(operation="retrieve")
   → document_analysis for PDFs
2. Entity profile: research_topic(mode="entity", topic=...) — one call
   fans out across every source and returns a unified report
3. Trust check: content_operations(operation="score", urls=[...])
4. Conflict check: content_operations(operation="find_conflicts",
   urls=[...], claim?=...)
5. Academic: scientific_research(operation="academic_search") →
   document_analysis on PDF links

💡 BEST PRACTICES:
- Every search tool attaches `quality` per result — weight findings by
  it when synthesizing; treat `confidence="low"` as a cue to cross-check
- Combine tools: search → score → retrieve → analyze → conflicts

🚀 PERFORMANCE:
- Multi-source tools fan out concurrently (asyncio.gather)
- Per-source failures are isolated; other sources still populate output
- Scrapling-backed search engines resist Cloudflare TLS fingerprinting
- GitHub rate limiting: 60 requests/hour unauthenticated

📊 MONITORING:
- Health: /batalion/health
- Metrics: /batalion/metrics
- Status: /batalion/status
- Tools: /batalion/tools
"""

# mask_error_details=True: generic exceptions surface as "Tool execution
# failed". Validation errors must raise ToolError to pass through unmasked.
app = FastMCP(
    name="OpenSearchBatalion",
    instructions=SERVER_INSTRUCTIONS,
    on_duplicate="error",
    mask_error_details=True,
)

register_middleware(app)

register_search_tools(app)
register_traversal_tools(app)
register_analysis_tools(app)
register_scientific_tools(app)
register_social_media_tools(app)
register_news_tools(app)
register_github_tools(app)
register_image_tools(app)
register_pdf_tools(app)

register_prompts(app)
register_custom_routes(app)

start_background_tasks()


def _wrap_http_app_with_security_middleware():
    """Wrap app.http_app() so FastMCP Cloud, which calls it directly and
    never enters __main__, still gets the CORS + null-id validators."""
    from starlette.middleware import Middleware

    _original_http_app = app.http_app

    def _http_app(**kwargs):
        middleware = list(kwargs.pop("middleware", None) or [])
        # Insert in reverse order so the first entry runs outermost
        middleware.insert(0, Middleware(NullIdValidationMiddleware))
        middleware.insert(0, Middleware(CORSOriginValidationMiddleware))
        return _original_http_app(middleware=middleware, **kwargs)

    app.http_app = _http_app


_wrap_http_app_with_security_middleware()

if __name__ == "__main__":
    if ENVIRONMENT == "production":
        logger.info(f"Starting OpenSearchBatalion in production mode on port {PORT}")
        app.run(transport="http", host="0.0.0.0", port=PORT, path=MCP_PATH, log_level=LOG_LEVEL)
    else:
        logger.info("Starting OpenSearchBatalion in development mode (stdio)")
        # For CLI compatibility, run directly with STDIO transport
        app.run()
