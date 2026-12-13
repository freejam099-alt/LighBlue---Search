"""
Search tools for FastMCP server.
Registers web_search across Google, Bing, DuckDuckGo, Yahoo, and Wikipedia.
"""

from typing import Annotated, Literal

from fastmcp import Context, FastMCP
from pydantic import Field

from open_search_batalion.tools.multi_search import web_search


def register_search_tools(mcp: FastMCP):
    """Register all search-related tools."""

    # No Google search tool - removed as requested

    @mcp.tool(
        name="web_search",
        description=(
            "Concurrent multi-engine web search across DuckDuckGo, Bing, "
            "Yahoo, and Wikipedia. Results are deduplicated and "
            "merged; failures on any single engine do not block the others."
        ),
        tags={
            "search",
            "web",
            "duckduckgo",
            "bing",
            "yahoo",
            "google",
            "wikipedia",
        },
        meta={
            "version": "2.0",
            "category": "Search",
            "engines": ["google", "bing", "duckduckgo", "yahoo", "wikipedia"],
        },
        annotations={
            "title": "Web Search",
            "readOnlyHint": True,
            "openWorldHint": True,
            "destructiveHint": False,
            "idempotentHint": False,
        },
        # 5 engines concurrent + optional per-result content fetch.
        timeout=90.0,
    )
    async def web_search_tool(
        ctx: Context,
        query: Annotated[
            str, Field(description="Search query string", min_length=2, max_length=500)
        ],
        num_results: Annotated[
            int,
            Field(description="Number of results per engine", ge=1, le=20, default=10),
        ] = 10,
        extract_content: Annotated[
            bool,
            Field(description="Whether to extract full page content", default=True),
        ] = True,
        follow_links: Annotated[
            bool, Field(description="Whether to follow internal links", default=True)
        ] = True,
        max_depth: Annotated[
            int,
            Field(description="Maximum depth for link following", ge=1, le=3, default=2),
        ] = 2,
        region: Annotated[
            str,
            Field(description="'auto' (detected from the query language: Indonesian -> id, else us) or a country: id, us, gb, au, sg, my, in, jp, kr, cn, ru, sa, th", default="auto"),
        ] = "auto",
        time_range: Annotated[
            Literal["any", "day", "week", "month", "year"],
            Field(description="Only results from the last day/week/month/year (Google, Bing, DuckDuckGo, Yahoo)", default="any"),
        ] = "any",
    ) -> str:
        """
        Multi-engine search across Google, Bing, DuckDuckGo, Yahoo, and Wikipedia
        with input sanitization and rate-limit protection.
        """
        from open_search_batalion.core.security.security import InputValidator

        validator = InputValidator()
        valid_query, cleaned_query = validator.validate_search_query(query)
        if not valid_query:
            await ctx.error(f"Query validation failed: {cleaned_query}")
            return f"❌ **Error:** Invalid query: {cleaned_query}"

        return await web_search(
            query=cleaned_query,
            ctx=ctx,
            num_results=num_results,
            extract_content=extract_content,
            follow_links=follow_links,
            max_depth=max_depth,
            region=region,
            time_range=time_range,
        )
