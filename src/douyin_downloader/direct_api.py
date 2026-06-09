"""
Direct API client for Douyin (iesdouyin.com).

Provides a lightweight alternative to Playwright-based extraction by
calling the iesdouyin.com web API v2 endpoints directly via aiohttp.

Key features:
- Single video lookup via iteminfo API
- User post listing with cursor-based pagination
- Cookie bridge: extract authenticated cookies from Playwright BrowserContext
  and reuse them for direct API calls (hybrid mode)
- Watermark-free video URLs (playwm → play transformation)

Reference: videodl project at ~/developer/video-download/Video-Downloader
"""

import asyncio
import logging
import random
from typing import AsyncIterator, Optional

import aiohttp

from .anti_block.xbogus import (
    build_signed_iteminfo_url,
    generate_ms_token,
)
from .extractors.base import (
    API_PATTERNS,
    BaseExtractor,
    DIRECT_API_ENDPOINTS,
)
from .models import VideoInfo

logger = logging.getLogger(__name__)

# ── Default headers (mobile Android UA from videodl reference) ────────────

DIRECT_API_UA = (
    "Mozilla/5.0 (Linux; Android 8.0; Pixel 2 Build/OPD3.170816.012) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/87.0.4280.88 Mobile Safari/537.36 Edg/87.0.664.66"
)

DEFAULT_HEADERS = {
    "User-Agent": DIRECT_API_UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.douyin.com/",
}


# ── Cookie bridge ─────────────────────────────────────────────────────────

async def cookies_from_playwright_context(context) -> dict[str, str]:
    """
    Extract cookies from a Playwright BrowserContext for use with aiohttp.

    This enables the hybrid pattern: use Playwright to establish a session
    (handling JS challenges, WebDriver detection), then extract the
    authenticated cookies and make faster direct API calls.

    Args:
        context: A Playwright BrowserContext (async).

    Returns:
        Dict of {cookie_name: cookie_value} for use in HTTP headers.
    """
    try:
        cookies = await context.cookies()
        return {
            c["name"]: c["value"]
            for c in cookies
            if c.get("name") and c.get("value")
        }
    except Exception as e:
        logger.warning(f"Failed to extract cookies from browser context: {e}")
        return {}


def cookies_to_header(cookies: dict[str, str]) -> str:
    """Convert cookie dict to a Cookie header string."""
    return "; ".join(f"{k}={v}" for k, v in cookies.items())


# ── Direct API client ─────────────────────────────────────────────────────

class DouyinDirectAPI:
    """
    Lightweight async client for iesdouyin.com direct API calls.

    Usage:
        api = DouyinDirectAPI()
        video = await api.fetch_video_info("7433177272075078975")
        await api.close()

    Or with cookies from Playwright:
        cookies = await cookies_from_playwright_context(browser_context)
        api = DouyinDirectAPI(cookies=cookies)
    """

    def __init__(
        self,
        cookies: Optional[dict[str, str]] = None,
        timeout: int = 30,
        headers: Optional[dict[str, str]] = None,
    ):
        """
        Args:
            cookies: Optional cookie dict (e.g. from cookies_from_playwright_context).
            timeout: HTTP request timeout in seconds.
            headers: Additional headers to merge with defaults.
        """
        self._cookies = cookies or {}
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._headers = {**DEFAULT_HEADERS, **(headers or {})}
        self._session: Optional[aiohttp.ClientSession] = None

    async def _ensure_session(self):
        """Lazily create the aiohttp session."""
        if self._session is None:
            cookie_jar = aiohttp.CookieJar()
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                cookie_jar=cookie_jar,
                headers=self._headers,
            )
            # Set cookies if provided
            if self._cookies:
                cookie_header = cookies_to_header(self._cookies)
                self._session.headers["Cookie"] = cookie_header

    async def close(self):
        """Close the aiohttp session."""
        if self._session:
            await self._session.close()
            self._session = None

    # ── Single video ──────────────────────────────────────────────────────

    async def fetch_video_raw(self, video_id: str) -> Optional[dict]:
        """
        Fetch raw video detail, trying signed API first, then direct API.

        Args:
            video_id: Douyin video ID (numeric string).

        Returns:
            Raw aweme detail dict, or None on failure.
        """
        await self._ensure_session()

        # ── Approach 1: Signed v1 API (douyin.com/aweme/v1/web/aweme/detail/) ─
        ua = self._headers.get("User-Agent", "")
        signed_url = build_signed_iteminfo_url(video_id, ua)
        if signed_url:
            try:
                async with self._session.get(signed_url) as response:
                    if response.status == 200:
                        data = await response.json()
                        aweme_detail = data.get("aweme_detail", {})
                        if aweme_detail and aweme_detail.get("aweme_id"):
                            logger.debug(
                                "Signed API success for video %s", video_id
                            )
                            return aweme_detail
                    else:
                        logger.debug(
                            "Signed API HTTP %d for video %s",
                            response.status, video_id,
                        )
            except Exception as e:
                logger.debug("Signed API failed for %s: %s", video_id, e)

        # ── Approach 2: Direct iesdouyin.com v2 API (may need cookies) ──────
        url = DIRECT_API_ENDPOINTS["video_iteminfo"].format(video_id=video_id)
        try:
            async with self._session.get(url) as response:
                if response.status != 200:
                    logger.warning(
                        f"Direct API returned HTTP {response.status} "
                        f"for video {video_id}"
                    )
                    return None

                data = await response.json()
                item_list = data.get("item_list", [])
                if not item_list:
                    logger.warning(f"No item_list in response for video {video_id}")
                    return None

                return item_list[0]

        except aiohttp.ClientError as e:
            logger.error(f"Direct API request failed for {video_id}: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error in fetch_video_raw({video_id}): {e}")
            return None

    async def fetch_video_info(self, video_id: str) -> Optional[VideoInfo]:
        """
        Fetch and parse a single video's info into a VideoInfo object.

        Uses BaseExtractor._parse_video() for consistent parsing between
        the Playwright and direct-API code paths.

        Args:
            video_id: Douyin video ID.

        Returns:
            VideoInfo with download_url (watermark-free), or None on failure.
        """
        aweme = await self.fetch_video_raw(video_id)
        if not aweme:
            return None

        try:
            video_info = BaseExtractor._parse_video(aweme)
            logger.debug(
                f"Direct API: parsed video {video_id} — "
                f"title={video_info.title[:40] if video_info.title else 'N/A'}"
            )
            return video_info
        except Exception as e:
            logger.error(f"Failed to parse aweme for {video_id}: {e}")
            return None

    # ── User posts ────────────────────────────────────────────────────────

    async def fetch_user_posts_raw(
        self,
        sec_uid: str,
        post_type: str = "post",
        count: int = 18,
        max_cursor: int = 0,
    ) -> Optional[dict]:
        """
        Fetch a single page of user posts from iesdouyin.com.

        Args:
            sec_uid: User's internal sec_uid (e.g. from URL or API response).
            post_type: "post" for public videos, "like" for liked videos.
            count: Number of items per page (max ~35, default 18).
            max_cursor: Pagination cursor (0 for first page).

        Returns:
            Raw API response dict with aweme_list, max_cursor, has_more,
            or None on failure.
        """
        await self._ensure_session()
        url = DIRECT_API_ENDPOINTS["user_posts"].format(
            post_type=post_type,
            sec_uid=sec_uid,
            count=count,
            max_cursor=max_cursor,
        )

        try:
            async with self._session.get(url) as response:
                if response.status != 200:
                    logger.warning(
                        f"Direct API user_posts HTTP {response.status} "
                        f"for sec_uid={sec_uid}"
                    )
                    return None

                data = await response.json()
                return data

        except aiohttp.ClientError as e:
            logger.error(f"Direct API user_posts failed: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error in fetch_user_posts_raw: {e}")
            return None

    async def fetch_user_posts_all(
        self,
        sec_uid: str,
        post_type: str = "post",
        count: int = 18,
        max_videos: int = 0,
        page_delay_min: float = 0.3,
        page_delay_max: float = 1.2,
    ) -> AsyncIterator[dict]:
        """
        Fetch all user videos via cursor-based pagination.

        Args:
            sec_uid: User's internal sec_uid.
            post_type: "post" or "like".
            count: Items per page.
            max_videos: Stop after this many videos (0 = unlimited).
            page_delay_min: Minimum delay between pages (seconds).
            page_delay_max: Maximum delay between pages (seconds).

        Yields:
            Individual aweme dicts from the aweme_list.
        """
        max_cursor = 0
        page_count = 0
        video_count = 0

        while True:
            page_count += 1
            logger.debug(
                f"Fetching user_posts page {page_count} "
                f"(sec_uid={sec_uid}, max_cursor={max_cursor})"
            )

            data = await self.fetch_user_posts_raw(
                sec_uid=sec_uid,
                post_type=post_type,
                count=count,
                max_cursor=max_cursor,
            )

            if not data:
                logger.warning(
                    f"No response for user_posts page {page_count}, stopping"
                )
                break

            aweme_list = data.get("aweme_list", [])
            if not aweme_list:
                logger.debug(f"Empty aweme_list on page {page_count}, stopping")
                break

            for aweme in aweme_list:
                if max_videos > 0 and video_count >= max_videos:
                    logger.info(f"Reached max_videos limit ({max_videos})")
                    return
                yield aweme
                video_count += 1

            max_cursor = data.get("max_cursor", 0)
            has_more = data.get("has_more", 0)

            if not has_more or max_cursor == 0:
                logger.debug(
                    f"No more pages (has_more={has_more}, "
                    f"max_cursor={max_cursor})"
                )
                break

            # Adaptive delay between pages (matches videodl reference)
            delay = random.uniform(page_delay_min, page_delay_max)
            await asyncio.sleep(delay)

    async def fetch_user_videos(
        self,
        sec_uid: str,
        max_videos: int = 0,
    ) -> list[VideoInfo]:
        """
        Fetch all user videos and parse into VideoInfo objects.

        Args:
            sec_uid: User's internal sec_uid.
            max_videos: Max videos to return (0 = unlimited).

        Returns:
            List of VideoInfo objects.
        """
        videos: list[VideoInfo] = []
        async for aweme in self.fetch_user_posts_all(
            sec_uid=sec_uid,
            max_videos=max_videos,
        ):
            try:
                video_info = BaseExtractor._parse_video(aweme)
                videos.append(video_info)
            except Exception as e:
                logger.error(f"Failed to parse aweme: {e}")
        return videos


# ── Convenience functions ─────────────────────────────────────────────────

async def quick_fetch_video(
    video_id: str,
    cookies: Optional[dict[str, str]] = None,
) -> Optional[VideoInfo]:
    """
    One-shot video lookup — creates a temporary DouyinDirectAPI,
    fetches the video, and cleans up.

    Ideal for quick single-video queries without managing session lifecycle.

    Args:
        video_id: Douyin video ID.
        cookies: Optional cookie dict from cookies_from_playwright_context().

    Returns:
        VideoInfo or None.
    """
    api = DouyinDirectAPI(cookies=cookies)
    try:
        return await api.fetch_video_info(video_id)
    finally:
        await api.close()


async def quick_fetch_user_videos(
    sec_uid: str,
    max_videos: int = 0,
    cookies: Optional[dict[str, str]] = None,
) -> list[VideoInfo]:
    """
    One-shot user video listing — creates a temporary DouyinDirectAPI,
    fetches all public videos, and cleans up.

    Args:
        sec_uid: User's internal sec_uid.
        max_videos: Max videos (0 = unlimited).
        cookies: Optional cookie dict.

    Returns:
        List of VideoInfo objects.
    """
    api = DouyinDirectAPI(cookies=cookies)
    try:
        return await api.fetch_user_videos(sec_uid=sec_uid, max_videos=max_videos)
    finally:
        await api.close()
