"""
Extractor for Douyin user profile pages.

Uses two-phase extraction:
  Phase 1: Collect video IDs + basic info from the aweme/post XHR.
  Phase 2: Visit each /video/{id} page for full detail + download URL.

Supports three pagination modes (config.extraction.pagination_mode):
  - scroll:  use browser scrolling to trigger XHR (existing behavior)
  - cursor:  use direct API with max_cursor pagination (lighter, more reliable)
  - hybrid:  scroll first, fall back to cursor if scroll stalls (default)
"""

import asyncio
import logging
from typing import AsyncIterator, Optional

from ..direct_api import DouyinDirectAPI, cookies_from_playwright_context
from ..models import VideoInfo
from .base import API_PATTERNS, BaseExtractor

logger = logging.getLogger(__name__)


class UserExtractor(BaseExtractor):
    """
    Extract videos from a Douyin user profile page.

    Two-phase approach:
    1. Intercept aweme/post API → collect video IDs and basic info.
    2. For each video ID, visit the individual video page to get the
       highest-quality download URL (with concurrency control).
    """

    async def extract(self) -> AsyncIterator[VideoInfo]:
        max_videos = self._config.extraction.max_videos_per_url
        seen_ids: set[str] = set()

        url = self._page.url
        logger.info(f"UserExtractor: navigating to {url}")

        # Step 1: Load the user page
        self._setup_response_listener(
            API_PATTERNS["user_posts"],
            API_PATTERNS["user_profile"],
        )
        try:
            await self._page.goto(url, wait_until="domcontentloaded")
        except Exception as e:
            logger.error(f"Failed to load user page: {e}")
            return

        await self._wait_for_capture(timeout=15.0, min_responses=1)
        # Brief pause to catch any late auto-triggered API calls
        # (e.g. user_profile may arrive slightly after user_posts)
        await asyncio.sleep(1.0)

        # Step 2: Extract initial page data from captured XHR, yield immediately
        first_cursor = 0
        has_more = False
        url_template = ""

        for resp_data in self._captured_responses:
            aweme_list = (
                resp_data.get("aweme_list", [])
                or resp_data.get("data", {}).get("aweme_list", [])
                or []
            )
            for aweme in aweme_list:
                vid = str(aweme.get("aweme_id", ""))
                if vid and vid not in seen_ids:
                    seen_ids.add(vid)
                    yield self._parse_video(aweme)

            mc = resp_data.get("max_cursor", 0)
            if mc > first_cursor:
                first_cursor = mc
            if resp_data.get("has_more", 0):
                has_more = True

        # Try known signing functions for cursor pagination
        _sign_fn_name = None
        for _fn in ["byted_acrawler.frontierSign", "byted_acrawler.sign"]:
            try:
                _result = await self._page.evaluate(
                    "(function(){ try { return typeof " + _fn +
                    " === 'function' ? 'exists' : 'notfn'; }"
                    " catch(e) { return 'missing'; } })()"
                )
                if _result == 'exists':
                    _sign_fn_name = _fn
                    logger.info("Found signing function: %s", _fn)
                    self._sign_fn_name = _sign_fn_name
                    break
            except Exception:
                pass
        if not _sign_fn_name:
            logger.warning("No signing function found")

        # Save the first captured API URL as pagination template
        for u in self._captured_urls:
            if "/aweme/v1/web/aweme/post/" in u and "max_cursor=" in u:
                url_template = u
                break
        if not url_template and self._captured_urls:
            url_template = self._captured_urls[0]

        # Extract total video count — check all possible sources
        total_videos = 0
        for resp_data in self._captured_responses:
            al = resp_data.get("aweme_list", []) or resp_data.get("data", {}).get("aweme_list", []) or []
            # Check request_item_cursor — might be a count
            ric = resp_data.get("request_item_cursor", "N/A")
            # Check time_list length

            if al:
                aw0 = al[0]
                author_data = aw0.get("author", {}) or {}
                # Check author for total_videos (fallback if user_profile not captured)
                # Check for stats at various levels
                for stats_path in [
                    ("author", "stats"),
                    ("author", "statistics"),
                    ("user", "stats"),
                    ("user", "statistics"),
                ]:
                    d = resp_data
                    for k in stats_path:
                        d = d.get(k, {}) or {}
                    if isinstance(d, dict) and d:
                        total_videos = d.get("video_count", 0) or d.get("aweme_count", 0) or d.get("total_video_count", 0)
                        if total_videos:
                            logger.info(f"Total videos found at {'/'.join(stats_path)}: {total_videos}")
                            break
                    if total_videos:
                        break
                if not total_videos:
                    # Also check aw0_user = aw0
                    user_data = aw0.get("user", {}) or {}
                    if user_data:
                        stats = user_data.get("stats", {}) or {}
                        total_videos = stats.get("video_count", 0) or 0
                        if total_videos:
                            logger.info(f"Total videos from aweme.user.stats: {total_videos}")
                if total_videos:
                    break
        # Separate check: look for user_profile API response
        for i, url in enumerate(self._captured_urls):
            if "aweme/v1/web/user/profile" in url and i < len(self._captured_responses):
                user_data = self._captured_responses[i].get("user", {}) or {}
                if user_data:
                    # Check stats at user.stats
                    stats = user_data.get("stats", {}) or {}
                    total_videos = stats.get("video_count", 0)
                    if total_videos:
                        logger.info(f"Total video count from user_profile.stats: {total_videos}")
                        break
                    # Also check direct fields on user_data
                    for field in ["video_count", "aweme_count", "item_count", "total_video_count"]:
                        if field in user_data and user_data[field]:
                            total_videos = int(user_data[field])
                            logger.info(f"Total video count from user_profile.{field}: {total_videos}")
                            break
                    if total_videos:
                        break
                    # Log what's available in user_data
                    logger.info(
                        "user_profile user data keys: %s (stats keys: %s)",
                        list(user_data.keys())[:20],
                        list(stats.keys())[:15] if stats else "none"
                    )

        if not total_videos:
            logger.info(
                "Total video count not found in API response "
                "(keys: %s)", list(self._captured_responses[0].keys())[:10]
            )
        self._page1_total_videos = total_videos

        logger.info(
            f"Initial yield: {len(seen_ids)} videos, "
            f"cursor={first_cursor}, has_more={has_more}, "
            f"total_videos={total_videos}"
        )

        # Step 3: Save pagination state for on-demand page fetching.
        # The caller (task_manager) uses these instance variables to
        # implement user-triggered pagination through separate API calls.
        self._page1_url_template = url_template
        self._page1_cursor = first_cursor
        self._page1_has_more = has_more

        logger.info(
            f"Extraction complete (page 1 only): {len(seen_ids)} videos, "
            f"cursor={first_cursor}, has_more={has_more}"
        )

    async def _collect_via_scroll(
        self,
        max_videos: int,
        max_pages: int,
        seen_ids: set[str],
    ) -> list[tuple[str, VideoInfo]]:
        """
        Phase 1 via scroll: navigate to user page, intercept aweme/post XHR,
        scroll to trigger more loads.

        Returns list of (video_id, VideoInfo) tuples.
        """
        collected: list[tuple[str, VideoInfo]] = []
        page_count = 0

        self._setup_response_listener(API_PATTERNS["user_posts"])

        try:
            await self._page.goto(self._page.url, wait_until="domcontentloaded")
        except Exception as e:
            logger.error(f"Failed to load user page: {e}")
            return collected

        await self._wait_for_capture(timeout=15.0, min_responses=1)

        if not self._captured_responses:
            logger.warning("No API response for user page. May be blocked.")
            return collected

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
                        logger.error(f"Error parsing aweme: {e}")

                if max_videos > 0 and len(collected) >= max_videos:
                    break

            if max_pages > 0 and page_count >= max_pages:
                break
            if max_videos > 0 and len(collected) >= max_videos:
                break

            last = new_responses[-1] if new_responses else {}
            max_cursor = last.get("max_cursor", 0)
            has_more = last.get("has_more", 0)

            logger.info(
                f"Page {page_count}: {len(collected)} videos so far, "
                f"has_more={has_more}, max_cursor={max_cursor}"
            )

            # Always try cursor-based fetching from browser context
            # (Douyin may return has_more=0 but still serve more pages
            #  when given a valid max_cursor)
            if max_cursor > 0:
                logger.info(
                    f"Trying browser-based cursor pagination "
                    f"(max_cursor={max_cursor})..."
                )
                cursor_collected = await self._fetch_via_browser_cursor(
                    max_cursor, max_videos, seen_ids
                )
                collected.extend(cursor_collected)
                break  # browser cursor handles its own pagination

            if not has_more:
                # Try to compute cursor from last video's create_time
                if collected and max_cursor == 0:
                    last_video = collected[-1][1]  # (video_id, VideoInfo)
                    if last_video.create_time:
                        computed_cursor = last_video.create_time * 1000
                        logger.info(
                            f"Computed cursor from last video: "
                            f"{computed_cursor}"
                        )
                        cursor_collected = await self._fetch_via_browser_cursor(
                            computed_cursor, max_videos, seen_ids
                        )
                        collected.extend(cursor_collected)
                        break

                logger.info(
                    "No more videos (has_more=0, max_cursor=0, "
                    "no computable cursor)"
                )
                break

            if max_videos > 0 and len(collected) >= max_videos:
                break

            if self._rate_limiter:
                await self._rate_limiter.wait()
            else:
                await asyncio.sleep(2)

            try:
                await self._page.evaluate(
                    "window.scrollTo(0, document.body.scrollHeight)"
                )
                await asyncio.sleep(3)
            except Exception:
                pass

            if not self._captured_responses:
                break

        return collected

    async def _fetch_single_cursor_page(
        self, url_template: str, cursor: int
    ) -> Optional[dict]:
        """
        Fetch a single cursor page via browser fetch() with credentials.

        Returns the raw API response dict, or None on failure.
        Unlike _fetch_via_browser_cursor, this fetches ONE page at a time
        so the caller can yield results progressively.
        """
        import re
        new_url = re.sub(r'max_cursor=\d+', f'max_cursor={cursor}', url_template)

        try:
            import json
            js_code = (
                "async () => {"
                "  const resp = await fetch('" + new_url + "', "
                "    {credentials: 'include'});"
                "  if (!resp.ok) return JSON.stringify({_http_status: resp.status});"
                "  const text = await resp.text();"
                "  return text;"
                "}"
            )
            raw = await self._page.evaluate(js_code)
            return json.loads(raw) if isinstance(raw, str) else raw
        except Exception as e:
            logger.warning(f"Single cursor page fetch failed (cursor={cursor}): {e}")
            return None


    async def _fetch_via_browser_cursor(
        self,
        start_cursor: int,
        max_videos: int,
        seen_ids: set[str],
    ) -> list[tuple[str, VideoInfo]]:
        """
        Use the captured XHR URL as a template for cursor-based pagination.

        Takes the full URL from the browser's first API call (which includes
        msToken, a_bogus, and all signatures), replaces max_cursor, and
        calls fetch() from within the page context.
        """
        collected: list[tuple[str, VideoInfo]] = []

        # Use the first captured XHR URL as a pagination template
        template_url = ""
        for url in self._captured_urls:
            if "/aweme/v1/web/aweme/post/" in url and "max_cursor=" in url:
                template_url = url
                break
        if not template_url and self._captured_urls:
            template_url = self._captured_urls[0]
        if not template_url:
            logger.warning("No captured XHR URL available for cursor pagination")
            return collected

        import re as _re
        max_cursor = start_cursor

        for page_num in range(20):
            if self._rate_limiter:
                await self._rate_limiter.wait()
            else:
                await asyncio.sleep(1)

            # Replace max_cursor in the template URL
            cursor_str = str(max_cursor) + "0" if not str(max_cursor).endswith("0") else str(max_cursor)
            new_url = _re.sub(
                r'max_cursor=\d+',
                f'max_cursor={max_cursor}',
                template_url,
            )

            logger.debug(
                f"Cursor fetch page {page_num + 1}: cursor={max_cursor}"
            )

            try:
                import json
                # Use credentials: include so cookies (sessionid) are sent
                # even for www-hj.douyin.com (cross-origin for www.douyin.com)
                js_code = (
                    "async () => {"
                    "  const resp = await fetch('" + new_url + "', "
                    "    {credentials: 'include'});"
                    "  if (!resp.ok) return JSON.stringify({_http_status: resp.status});"
                    "  const text = await resp.text();"
                    "  return text;"
                    "}"
                )
                raw = await self._page.evaluate(js_code)
                result = json.loads(raw) if isinstance(raw, str) else raw
            except Exception as e:
                logger.warning(f"Cursor fetch failed: {e}")
                break

            if not result:
                break

            aweme_list = result.get("aweme_list", [])
            if not aweme_list:
                status_code = result.get("status_code", "?")
                status_msg = result.get("status_msg", "")
                logger.info(
                    f"Cursor page {page_num + 1}: "
                    f"empty aweme_list, status_code={status_code}, "
                    f"msg={status_msg}"
                )
                if status_code != 0:
                    break

            for aweme in aweme_list:
                video_id = str(aweme.get("aweme_id", ""))
                if not video_id or video_id in seen_ids:
                    continue
                seen_ids.add(video_id)
                try:
                    basic_info = self._parse_video(aweme)
                    collected.append((video_id, basic_info))
                except Exception as e:
                    logger.error(f"Error parsing aweme from cursor: {e}")

            max_cursor = result.get("max_cursor", 0)
            has_more = result.get("has_more", 0)

            logger.info(
                f"Cursor page {page_num + 1}: "
                f"got {len(aweme_list)} videos, "
                f"has_more={has_more}, max_cursor={max_cursor}"
            )

            if not has_more or max_cursor == 0:
                break
            if max_videos > 0 and len(collected) >= max_videos:
                break

        logger.info(
            f"Cursor pagination: {len(collected)} additional videos"
        )
        return collected
    async def _collect_via_cursor(
        self,
        max_videos: int,
        max_pages: int,
    ) -> AsyncIterator[tuple[str, VideoInfo]]:
        """
        Phase 1 via cursor: use DouyinDirectAPI with max_cursor pagination.

        Extracts cookies from the existing Playwright browser context,
        then makes direct HTTP calls to the iesdouyin.com user_posts API.

        Yields (video_id, VideoInfo) tuples.
        """
        # Extract sec_uid from the page URL or first captured response
        sec_uid = self._extract_sec_uid()
        if not sec_uid:
            logger.error(
                "Cannot use cursor pagination: no sec_uid found. "
                "The user page may not have loaded correctly."
            )
            return

        # Extract cookies from the Playwright browser context
        cookies = {}
        if self._browser_context:
            cookies = await cookies_from_playwright_context(
                self._browser_context
            )
            if cookies:
                logger.debug(
                    f"Extracted {len(cookies)} cookies from browser context"
                )
            else:
                logger.warning("No cookies extracted from browser context")

        api = DouyinDirectAPI(cookies=cookies)
        try:
            video_count = 0
            page_count = 0

            async for aweme in api.fetch_user_posts_all(
                sec_uid=sec_uid,
                max_videos=max_videos,
            ):
                page_count += 1
                video_id = str(aweme.get("aweme_id", ""))
                if not video_id:
                    continue

                try:
                    basic_info = self._parse_video(aweme)
                    yield (video_id, basic_info)
                    video_count += 1
                except Exception as e:
                    logger.error(f"Error parsing aweme from cursor: {e}")

                if max_pages > 0 and page_count >= max_pages:
                    break

            logger.debug(
                f"Cursor pagination yielded {video_count} videos "
                f"across {page_count} pages"
            )
        finally:
            await api.close()

    def _extract_sec_uid(self) -> str:
        """
        Extract the sec_uid (internal user identifier) for direct API calls.

        Tries multiple sources in order:
        1. Captured XHR response (aweme_list[0].author.sec_uid)
        2. Page URL path (/user/{sec_uid})
        3. Page content (embedded JSON data)

        Returns:
            sec_uid string, or empty string if not found.
        """
        # Source 1: Captured API responses
        for response_data in self._captured_responses:
            aweme_list = (
                response_data.get("aweme_list", [])
                or response_data.get("data", {}).get("aweme_list", [])
                or []
            )
            for aweme in aweme_list:
                author = aweme.get("author", {}) or {}
                sec_uid = author.get("sec_uid", "")
                if sec_uid:
                    logger.debug(f"Extracted sec_uid from aweme: {sec_uid}")
                    return sec_uid

        # Source 2: Page URL
        import re
        url = self._page.url
        match = re.search(r'/user/([a-zA-Z0-9_-]+)', url)
        if match:
            sec_uid = match.group(1)
            logger.debug(f"Extracted sec_uid from URL: {sec_uid}")
            return sec_uid

        logger.warning("Could not extract sec_uid from any source")
        return ""

