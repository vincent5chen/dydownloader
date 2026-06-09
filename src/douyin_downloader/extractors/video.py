"""
Extractor for single Douyin video pages.
"""

import asyncio
import logging
from typing import AsyncIterator

from ..models import VideoInfo
from .base import API_PATTERNS, BaseExtractor

logger = logging.getLogger(__name__)


class VideoExtractor(BaseExtractor):
    """
    Extract information from a single Douyin video page.

    Navigates to douyin.com/video/{id}, intercepts the aweme/detail
    API response, and parses the video information.
    """

    async def extract(self) -> AsyncIterator[VideoInfo]:
        """
        Extract the single video.

        Yields:
            One VideoInfo object for the video.
        """
        # Set up XHR interception for the video detail API
        self._setup_response_listener(API_PATTERNS["video_detail"])

        # Navigate to the video page
        url = self._page.url
        logger.info(f"Navigating to video page: {url}")

        # Navigate and wait for the page to load
        try:
            await self._page.goto(url, wait_until="domcontentloaded")
        except Exception as e:
            logger.error(f"Failed to load video page: {e}")
            return

        # Wait for the API response to be captured
        await self._wait_for_capture(timeout=10.0, min_responses=1)

        if not self._captured_responses:
            # Try waiting a bit more — the XHR might be delayed
            logger.debug("No response captured yet, waiting longer...")
            await asyncio.sleep(3)
            await self._wait_for_capture(timeout=8.0, min_responses=1)

        if not self._captured_responses:
            logger.warning(
                "Could not capture video detail API response. "
                "The page may require login or be rate-limited."
            )
            return

        # Parse the captured response
        for response_data in self._captured_responses:
            try:
                aweme_detail = response_data.get("aweme_detail", {})
                if not aweme_detail:
                    # Some API versions nest differently
                    aweme_detail = response_data.get("data", {}).get("aweme_detail", {})
                if not aweme_detail:
                    # Direct aweme format
                    aweme_detail = response_data

                if not aweme_detail or not aweme_detail.get("aweme_id"):
                    continue

                video_info = self._parse_video(aweme_detail)
                logger.info(f"Extracted video: {video_info.title[:50]}...")
                yield video_info
                return  # Single video — done after one
            except Exception as e:
                logger.error(f"Error parsing video detail: {e}", exc_info=True)

        if not self._captured_responses:
            logger.warning("No video data found in captured responses.")
