"""
Extractor for Douyin topic / hashtag pages.

Uses two-phase extraction:
  Phase 1: Collect video IDs from the topic listing XHR.
  Phase 2: Visit each /video/{id} page for full detail + download URL.
"""

import asyncio
import logging
from typing import AsyncIterator

from ..models import VideoInfo
from .base import API_PATTERNS, BaseExtractor

logger = logging.getLogger(__name__)


class TopicExtractor(BaseExtractor):
    """Extract videos from a Douyin topic/hashtag page."""

    async def extract(self) -> AsyncIterator[VideoInfo]:
        max_videos = self._config.extraction.max_videos_per_url
        max_pages = self._config.extraction.max_pages
        page_count = 0
        collected: list[tuple[str, VideoInfo]] = []
        seen_ids: set[str] = set()

        # ── Phase 1: Collect video IDs from topic listing ──────────────
        self._setup_response_listener(
            API_PATTERNS["topic_feed"],
            API_PATTERNS["search_items"],
        )

        url = self._page.url
        logger.info(f"Phase 1: Navigating to topic page: {url}")

        try:
            await self._page.goto(url, wait_until="domcontentloaded")
        except Exception as e:
            logger.error(f"Failed to load topic page: {e}")
            return

        await self._wait_for_capture(timeout=15.0, min_responses=1)

        while True:
            page_count += 1
            new_responses = list(self._captured_responses)
            self._captured_responses.clear()

            for response_data in new_responses:
                aweme_list = (
                    response_data.get("aweme_list", [])
                    or response_data.get("data", {}).get("aweme_list", [])
                    or response_data.get("list", [])
                )
                for aweme in aweme_list:
                    video_id = str(aweme.get("aweme_id", ""))
                    if not video_id or video_id in seen_ids:
                        continue
                    seen_ids.add(video_id)
                    try:
                        basic_info = self._parse_video(aweme)
                        collected.append((video_id, basic_info))
                        if max_videos > 0 and len(collected) >= max_videos:
                            break
                    except Exception as e:
                        logger.error(f"Error parsing topic aweme: {e}")

                if max_videos > 0 and len(collected) >= max_videos:
                    break

            if max_pages > 0 and page_count >= max_pages:
                break
            if max_videos > 0 and len(collected) >= max_videos:
                break

            last = new_responses[-1] if new_responses else {}
            if not last.get("has_more", 1):
                break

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

        logger.info(f"Phase 1 complete: {len(collected)} video IDs from topic")

        if collected:
            async for video in self._resolve_details(collected):
                yield video

