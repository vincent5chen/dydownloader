"""
Extractor factory: dispatches to the correct extractor based on PageType.
"""

import logging
from typing import Optional

from playwright.async_api import BrowserContext, Page

from ..config import Settings
from ..models import PageType
from ..rate_limiter import AdaptiveRateLimiter
from .base import BaseExtractor
from .music import MusicExtractor
from .search import SearchExtractor
from .topic import TopicExtractor
from .user import UserExtractor
from .video import VideoExtractor

logger = logging.getLogger(__name__)

# ── Registry ────────────────────────────────────────────────────────────────

_EXTRACTOR_REGISTRY: dict[PageType, type[BaseExtractor]] = {
    PageType.SINGLE_VIDEO: VideoExtractor,
    PageType.USER_PROFILE: UserExtractor,
    PageType.SEARCH: SearchExtractor,
    PageType.TOPIC: TopicExtractor,
    PageType.MUSIC: MusicExtractor,
}

# Page types that are still under active development (API patterns may be
# unstable). They are functional but should be used with caution.
_EXPERIMENTAL_TYPES: set[PageType] = {
    PageType.SEARCH,
    PageType.TOPIC,
    PageType.MUSIC,
}


def create_extractor(
    page_type: PageType,
    page: Page,
    config: Settings,
    rate_limiter: Optional[AdaptiveRateLimiter] = None,
    browser_context: Optional[BrowserContext] = None,
) -> BaseExtractor:
    """
    Create an extractor instance for the given page type.

    Args:
        page_type: Type of Douyin page to extract from.
        page: Playwright Page instance, navigated to the target.
        config: Application settings.
        rate_limiter: Optional rate limiter for page operations.
        browser_context: Browser context for creating new pages during
            two-phase video detail resolution (needed by list extractors).

    Returns:
        An extractor instance.

    Raises:
        ValueError: If no extractor exists for the page type.
    """
    if page_type == PageType.SHORT_LINK:
        raise ValueError(
            "Short links must be resolved before creating an extractor. "
            "Use session_manager.resolve_short_link() first."
        )

    extractor_class = _EXTRACTOR_REGISTRY.get(page_type)
    if extractor_class is None:
        raise ValueError(
            f"No extractor available for page type: {page_type}"
        )

    if page_type in _EXPERIMENTAL_TYPES:
        logger.warning(
            "⚠️  %s is an experimental feature — API patterns may be unstable. "
            "Use with caution.",
            page_type.name,
        )

    return extractor_class(
        page=page,
        config=config,
        rate_limiter=rate_limiter,
        browser_context=browser_context,
    )
