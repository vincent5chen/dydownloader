"""
Extractor for Douyin search results pages.

Uses two-phase extraction:
  Phase 1: Collect video IDs + basic info from the search listing XHR.
  Phase 2: Visit each /video/{id} page for full detail + download URL.
"""

import asyncio
import logging
from typing import AsyncIterator

from ..models import VideoInfo
from .base import API_PATTERNS, BaseExtractor

logger = logging.getLogger(__name__)


class SearchExtractor(BaseExtractor):
    """
    Extract videos from Douyin search results.

    Two-phase approach:
    1. Intercept search listing API → collect video IDs and basic info.
    2. For each video ID, visit the individual video page to get the
       highest-quality download URL (with concurrency control).
    """

    async def extract(self) -> AsyncIterator[VideoInfo]:
        max_videos = self._config.extraction.max_videos_per_url
        max_pages = self._config.extraction.max_pages
        page_count = 0
        # Phase 1 collected data: (video_id, basic_video_info)
        collected: list[tuple[str, VideoInfo]] = []
        seen_ids: set[str] = set()

        # ── Phase 1: Collect video IDs from search listing ──────────────
        self._setup_response_listener(
            API_PATTERNS["search_items"],
            API_PATTERNS["general_search"],
        )

        url = self._page.url
        logger.info(f"Phase 1: Navigating to search page: {url}")

        try:
            await self._page.goto(url, wait_until="domcontentloaded")
        except Exception as e:
            logger.error(f"Failed to load search page: {e}")
            return

        await self._wait_for_capture(timeout=15.0, min_responses=1)

        while True:
            page_count += 1
            new_responses = list(self._captured_responses)
            self._captured_responses.clear()

            for response_data in new_responses:
                items: list = []
                for key in ("data", "aweme_list", "list", "item_list"):
                    val = response_data.get(key)
                    if isinstance(val, list):
                        items = val
                        break

                if not items:
                    data = response_data.get("data", {})
                    if isinstance(data, dict):
                        items = data.get("items", []) or data.get("aweme_list", []) or []

                for item in items:
                    aweme = item.get("aweme_info", item) if isinstance(item, dict) else item
                    if not isinstance(aweme, dict):
                        continue

                    video_id = str(aweme.get("aweme_id", ""))
                    if not video_id or video_id in seen_ids:
                        continue
                    seen_ids.add(video_id)

                    try:
                        # Parse basic info from listing (download_url may be empty)
                        basic_info = self._parse_video(aweme)
                        collected.append((video_id, basic_info))

                        if max_videos > 0 and len(collected) >= max_videos:
                            break
                    except Exception as e:
                        logger.error(f"Error parsing search result: {e}")

                if max_videos > 0 and len(collected) >= max_videos:
                    break

            if max_pages > 0 and page_count >= max_pages:
                break
            if max_videos > 0 and len(collected) >= max_videos:
                break

            last = new_responses[-1] if new_responses else {}
            has_more = last.get("has_more", 1)
            if not has_more:
                logger.info("No more search results.")
                break

            # Scroll for more
            if self._rate_limiter:
                await self._rate_limiter.wait()
            else:
                await asyncio.sleep(2)

            try:
                await self._page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await asyncio.sleep(3)
            except Exception:
                pass

            if not self._captured_responses:
                break

        logger.info(
            f"Phase 1 complete: {len(collected)} video IDs from search"
        )

        # ── Phase 2: Resolve each video's detail page ──────────────────
        if collected:
            async for video in self._resolve_details(collected):
                yield video

