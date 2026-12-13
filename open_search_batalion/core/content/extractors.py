#!/usr/bin/env python3
"""
Unified content extractors for OpenSearchBatalion.
"""

from open_search_batalion.utils.dom import css_first
from abc import ABC, abstractmethod
from typing import Any

from scrapling.parser import Selector

from open_search_batalion.logging.logger import logger


class BaseContentExtractor(ABC):
    """Base class for content extractors."""

    def __init__(self):
        pass

    @abstractmethod
    def extract(self, content: str) -> Any:
        pass


class UnifiedContentExtractor(BaseContentExtractor):
    """Extracts readable text from HTML using Scrapling's Selector."""

    def extract(self, content: str) -> str:
        if not content:
            return ""
        try:
            return self.extract_from_selector(Selector(content=content))
        except Exception as e:
            logger.error("Content extraction failed: %s", e)
            return ""

    def extract_from_selector(self, sel) -> str:
        try:
            for css in (
                "main",
                '[role="main"]',
                ".main-content",
                ".content",
                ".post-content",
                ".article-content",
                "#content",
                "#main",
                ".entry-content",
                ".post-body",
                ".article-body",
                "body",
            ):
                el = css_first(sel, css)
                if el:
                    text = el.get_all_text(
                        separator=" ",
                        strip=True,
                        ignore_tags=("script", "style", "nav", "footer", "header", "aside"),
                    )
                    if len(text) > 100:
                        return text
            logger.warning("UnifiedContentExtractor: no content area found")
            return ""
        except Exception as e:
            logger.error("Content extraction failed: %s", e)
            return ""
