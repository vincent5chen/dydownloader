"""
Base extractor with XHR response interception pattern.

The key insight: instead of calling Douyin APIs directly (which requires
signature generation for a-bogus, msToken, etc.), we intercept the browser's
own XHR responses. The browser naturally handles all JavaScript signatures.
"""

import asyncio
import json
import logging
from typing import AsyncIterator, Optional

from playwright.async_api import BrowserContext, Page, Response

from ..config import Settings
from ..models import AuthorInfo, VideoInfo
from ..rate_limiter import AdaptiveRateLimiter

logger = logging.getLogger(__name__)


# ── Known Douyin API URL patterns we want to intercept ──────────────────────

API_PATTERNS = {
    # v1 endpoints (legacy)
    "video_detail": "aweme/v1/web/aweme/detail",
    "user_posts": "aweme/v1/web/aweme/post",
    "search_items": "aweme/v1/web/search/item",
    "user_profile": "aweme/v1/web/user/profile/other",
    "topic_feed": "aweme/v1/web/aweme/topic",
    "music_feed": "aweme/v1/web/music/aweme",
    "general_search": "aweme/v1/web/general/search",
    "related_feed": "aweme/v1/web/aweme/related",
    # v2 endpoints (newer, use iteminfo/item_list patterns)
    "video_detail_v2": "web/api/v2/aweme/iteminfo",
    "user_posts_v2": "web/api/v2/aweme/post",
    "search_v2": "web/api/v2/search/item",
    # Additional patterns
    "aweme_detail_v2": "aweme/v1/web/aweme/detail",  # keep for backward compat
}

# ── Direct API endpoints (iesdouyin.com — no browser needed) ──────────────
# These are the web API v2 endpoints used by the videodl reference project.
# They can be called directly via HTTP (with appropriate headers/cookies)
# and serve as a lightweight fallback when Playwright interception is
# unavailable or too heavy.
DIRECT_API_ENDPOINTS = {
    "video_iteminfo": (
        "https://www.iesdouyin.com/web/api/v2/aweme/iteminfo/"
        "?item_ids={video_id}"
    ),
    "user_posts": (
        "https://www.iesdouyin.com/web/api/v2/aweme/{post_type}/"
        "?sec_uid={sec_uid}&count={count}&max_cursor={max_cursor}"
    ),
}


class BaseExtractor:
    """Abstract base for all page-type extractors."""

    def __init__(
        self,
        page: Page,
        config: Settings,
        rate_limiter: Optional[AdaptiveRateLimiter] = None,
        browser_context: Optional[BrowserContext] = None,
    ):
        """
        Args:
            page: A Playwright Page from the session manager.
            config: Application settings.
            rate_limiter: Optional rate limiter for scroll/page operations.
            browser_context: Browser context for creating new pages (needed
                by list extractors for two-phase video detail resolution).
        """
        self._page = page
        self._config = config
        self._rate_limiter = rate_limiter
        self._browser_context = browser_context
        self._captured_responses: list[dict] = []
        self._captured_urls: list[str] = []

    async def extract(self) -> AsyncIterator[VideoInfo]:
        """
        Extract video information, yielding VideoInfo objects.

        Subclasses must implement this.
        """
        raise NotImplementedError

    async def close(self):
        """Close the page when done."""
        try:
            await self._page.close()
        except Exception:
            pass

    # ── Two-phase video detail resolution ──────────────────────────────────

    async def _resolve_video_detail(
        self,
        video_id: str,
        semaphore: asyncio.Semaphore,
    ) -> Optional[VideoInfo]:
        """
        Resolve full video detail by visiting the individual video page.

        For list pages (search/user/topic/music), the listing API response
        often lacks download URLs or has incomplete info. This method visits
        the actual video page to capture the full aweme/detail API response
        containing the highest-quality download URL.

        Args:
            video_id: The Douyin video ID.
            semaphore: Controls concurrent page visits to avoid blocking.

        Returns:
            VideoInfo with download_url populated, or None on failure.
        """
        if not self._browser_context:
            logger.warning(
                f"No browser_context available, cannot resolve detail "
                f"for video {video_id}"
            )
            return None

        async with semaphore:
            page = None
            try:
                # Rate limit before navigating
                if self._rate_limiter:
                    await self._rate_limiter.wait()
                else:
                    await asyncio.sleep(1.5)

                page = await self._browser_context.new_page()
                page.set_default_timeout(self._config.browser.timeout_ms)

                # Set up interception for the video detail API on this page
                captured: list[dict] = []

                async def on_response(response: Response):
                    if not response.ok:
                        return
                    if API_PATTERNS["video_detail"] not in response.url:
                        return
                    try:
                        body = await response.json()
                        captured.append(body)
                    except Exception:
                        pass

                page.on("response", on_response)

                # Navigate to the individual video page
                video_url = f"https://www.douyin.com/video/{video_id}"
                logger.debug(f"Resolving detail: {video_url}")

                try:
                    await page.goto(video_url, wait_until="domcontentloaded")
                except Exception as e:
                    logger.warning(f"Failed to load {video_url}: {e}")
                    return None

                # Wait for the API response
                waited = 0
                while not captured and waited < 8:
                    await asyncio.sleep(0.5)
                    waited += 0.5

                if not captured:
                    logger.warning(
                        f"No detail API captured for video {video_id}"
                    )
                    return None

                # Parse the captured response
                for response_data in captured:
                    aweme_detail = (
                        response_data.get("aweme_detail", {})
                        or response_data.get("data", {}).get("aweme_detail", {})
                    )
                    if not aweme_detail:
                        aweme_detail = response_data

                    if aweme_detail.get("aweme_id"):
                        video_info = self._parse_video(aweme_detail)
                        logger.debug(
                            f"Resolved detail for {video_id}: "
                            f"download_url={'yes' if video_info.download_url else 'no'}"
                        )
                        return video_info

                logger.warning(f"No valid aweme_detail for video {video_id}")
                return None

            except Exception as e:
                logger.error(f"Error resolving detail for {video_id}: {e}")
                return None
            finally:
                if page:
                    try:
                        await page.close()
                    except Exception:
                        pass

    async def _resolve_details(
        self, collected: list[tuple[str, VideoInfo]]
    ) -> AsyncIterator[VideoInfo]:
        """
        Phase 2: Visit each video's detail page to get download URLs.

        Controls concurrency via semaphore to avoid triggering anti-bot measures.
        Shared by SearchExtractor, TopicExtractor, MusicExtractor, UserExtractor.
        """
        concurrency = max(1, self._config.rate_limit.video_detail_concurrency)
        semaphore = asyncio.Semaphore(concurrency)
        logger.info(
            "Phase 2: Resolving %d video details (concurrency=%d)...",
            len(collected), concurrency,
        )

        async def resolve_one(video_id: str, basic: VideoInfo) -> VideoInfo:
            detail = await self._resolve_video_detail(video_id, semaphore)
            if detail is not None:
                if detail.download_url:
                    basic.download_url = detail.download_url
                if detail.like_count > basic.like_count:
                    basic.like_count = detail.like_count
                if detail.comment_count > basic.comment_count:
                    basic.comment_count = detail.comment_count
                if detail.share_count > basic.share_count:
                    basic.share_count = detail.share_count
                if detail.view_count > basic.view_count:
                    basic.view_count = detail.view_count
                if detail.duration_ms and not basic.duration_ms:
                    basic.duration_ms = detail.duration_ms
                if detail.cover_url and not basic.cover_url:
                    basic.cover_url = detail.cover_url
            else:
                logger.warning(
                    "Could not resolve detail for video %s, using listing data only",
                    video_id,
                )
            return basic

        tasks = [resolve_one(vid, basic) for vid, basic in collected]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error("Error resolving %s: %s", collected[i][0], result)
                yield collected[i][1]
            else:
                yield result

        logger.info("Phase 2 complete: %d videos resolved", len(results))

    # ── XHR interception setup ──────────────────────────────────────────────

    def _setup_response_listener(self, *url_patterns: str):
        """
        Set up a listener that captures JSON responses matching the patterns.

        Args:
            url_patterns: Substrings to match in response URLs (OR logic).
        """
        async def on_response(response: Response):
            """Callback: capture matching XHR/fetch responses."""
            if not response.ok:
                return
            url = response.url
            if not any(pattern in url for pattern in url_patterns):
                return
            try:
                content_type = response.headers.get("content-type", "")
                if "json" not in content_type and "javascript" not in content_type:
                    # Some API responses have text/javascript content-type
                    if "application/json" not in content_type:
                        # Try to parse anyway
                        pass
                body = await response.json()
            except Exception:
                # Some responses aren't JSON (images, etc.) — skip silently
                return

            logger.debug(f"Captured API response: {url}")
            self._captured_urls.append(url)
            self._captured_responses.append(body)

        self._page.on("response", on_response)

    async def _wait_for_capture(
        self,
        timeout: float = 15.0,
        min_responses: int = 1,
    ) -> list[dict]:
        """
        Wait until at least min_responses have been captured, or timeout.

        Args:
            timeout: Maximum seconds to wait.
            min_responses: Minimum number of responses to capture.

        Returns:
            List of captured response JSON bodies.
        """
        start = asyncio.get_event_loop().time()
        while len(self._captured_responses) < min_responses:
            elapsed = asyncio.get_event_loop().time() - start
            if elapsed > timeout:
                logger.warning(
                    f"Timeout waiting for API response "
                    f"(got {len(self._captured_responses)}/{min_responses})"
                )
                break
            await asyncio.sleep(0.5)

        return self._captured_responses

    # ── Parsing helpers ─────────────────────────────────────────────────────

    @staticmethod
    def _parse_author(author_data: dict) -> AuthorInfo:
        """Parse author/creator info from API response data."""
        if not author_data:
            return AuthorInfo()
        stats = author_data.get("stats", {}) or {}
        return AuthorInfo(
            user_id=author_data.get("uid", ""),
            nickname=author_data.get("nickname", ""),
            signature=author_data.get("signature", ""),
            avatar_url=(
                author_data.get("avatar_thumb", {}) or {}
            ).get("url_list", [""])[0]
            if author_data.get("avatar_thumb")
            else author_data.get("avatar_168x168", {}).get("url_list", [""])[0]
            if author_data.get("avatar_168x168")
            else "",
            follower_count=stats.get("follower_count", 0),
            following_count=stats.get("following_count", 0),
            total_favorited=stats.get("total_favorited", 0),
            video_count=stats.get("video_count", 0),
        )

    @staticmethod
    def _parse_video(aweme: dict) -> VideoInfo:
        """
        Parse a single aweme (video) object from API response.

        Extracts the highest quality download URL from the video data.

        Args:
            aweme: The aweme/aweme_detail dict from API response.

        Returns:
            VideoInfo with all available fields.
        """
        # Statistics
        stats = aweme.get("statistics", {}) or {}

        # Author
        author_data = aweme.get("author", {}) or {}

        # Music
        music_data = aweme.get("music", {}) or {}

        # Video download URL — pick highest quality
        video_data = aweme.get("video", {}) or {}
        download_url = BaseExtractor._get_best_video_url(video_data)

        # Tags / hashtags from text_extra or cha_list
        tags: list[str] = []
        text_extra = aweme.get("text_extra", []) or []
        for item in text_extra:
            if item.get("hashtag_name"):
                tags.append(item["hashtag_name"])
        # Also check cha_list (challenge/topic list)
        cha_list = aweme.get("cha_list", []) or []
        for item in cha_list:
            if item.get("cha_name"):
                tags.append(item["cha_name"])

        # Cover image
        cover_data = aweme.get("video", {}).get("cover", {}) or {}
        cover_url = (
            cover_data.get("url_list", [""])[0]
            if cover_data.get("url_list")
            else ""
        )

        # Title / description
        title = aweme.get("desc", "") or aweme.get("title", "") or ""

        video_id = aweme.get("aweme_id", "") or str(aweme.get("aweme_id", ""))

        return VideoInfo(
            video_id=str(video_id),
            url=f"https://www.douyin.com/video/{video_id}",
            title=title,
            tags=tags,
            like_count=stats.get("digg_count", 0) or stats.get("diggCount", 0),
            comment_count=stats.get("comment_count", 0) or stats.get("commentCount", 0),
            share_count=stats.get("share_count", 0) or stats.get("shareCount", 0),
            collect_count=stats.get("collect_count", 0) or stats.get("collectCount", 0),
            view_count=stats.get("play_count", 0) or stats.get("playCount", 0),
            duration_ms=video_data.get("duration", 0) or aweme.get("duration", 0),
            cover_url=cover_url,
            download_url=download_url,
            author=BaseExtractor._parse_author(author_data),
            music_title=music_data.get("title", "") if music_data else None,
            create_time=aweme.get("create_time", 0) or aweme.get("createTime", 0),
        )

    @staticmethod
    def _strip_watermark(url: str) -> str:
        """
        Remove watermark from a Douyin CDN video URL.

        Douyin watermarks videos by embedding "playwm" in the CDN URL path.
        Replacing it with "play" returns the watermark-free version of
        the same video at the same quality.

        This is a best-effort, pass-through operation: if the watermark
        pattern is not found, the original URL is returned unchanged.

        Reference: videodl project (douyin.py singleparse method).
        """
        if not url:
            return url
        if 'playwm' in url:
            url = url.replace('playwm', 'play')
            logger.debug(f"Stripped watermark from video URL")
        return url

    @staticmethod
    def _get_best_video_url(video_data: dict) -> str:
        """
        Extract the highest-quality video download URL.

        Douyin provides multiple quality levels in the video data.
        We prefer: bit_rate with highest quality > download_addr > play_addr.
        All returned URLs have watermark stripped via _strip_watermark().

        Args:
            video_data: The 'video' dict from an aweme.

        Returns:
            The best available video URL (watermark-free), or empty string.
        """
        if not video_data:
            return ""

        # Option 1: bit_rate list — each entry has a play_addr with different quality
        bit_rate_list = video_data.get("bit_rate", []) or []
        if bit_rate_list:
            # Sort by bit_rate descending to get highest quality
            best = sorted(
                bit_rate_list,
                key=lambda x: x.get("bit_rate", 0),
                reverse=True,
            )[0]
            play_addr = best.get("play_addr", {}) or {}
            url_list = play_addr.get("url_list", [])
            if url_list:
                return BaseExtractor._strip_watermark(url_list[0])

        # Option 2: download_addr (often highest quality, may be watermarked)
        download_addr = video_data.get("download_addr", {}) or {}
        url_list = download_addr.get("url_list", [])
        if url_list:
            return BaseExtractor._strip_watermark(url_list[0])

        # Option 3: play_addr (standard quality)
        play_addr = video_data.get("play_addr", {}) or {}
        url_list = play_addr.get("url_list", [])
        if url_list:
            return BaseExtractor._strip_watermark(url_list[0])

        # Option 4: fallback to play_addr_h264
        play_addr_h264 = video_data.get("play_addr_h264", {}) or {}
        url_list = play_addr_h264.get("url_list", [])
        if url_list:
            return BaseExtractor._strip_watermark(url_list[0])

        return ""
