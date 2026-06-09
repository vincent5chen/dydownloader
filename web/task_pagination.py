"""
Pagination mixin — page fetching, caching, cursor management.
"""

import asyncio
import json
import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from douyin_downloader.database_async import AsyncVideoRepository
from douyin_downloader.extractors.base import BaseExtractor

logger = logging.getLogger(__name__)


class PaginationMixin:
    """Provides fetch_page, _fetch_and_cache_page, _store_pagination_state,
    and _sync_cached_task methods. Mixed into TaskManager."""

    # ── Pagination state ──────────────────────────────────────────────────

    async def _store_pagination_state(self, task_id: str, extractor):
        task = self._tasks.get(task_id)
        if not task:
            return
        task.url_template = getattr(extractor, '_page1_url_template', '')
        task.cursor = getattr(extractor, '_page1_cursor', 0)
        task.has_more = getattr(extractor, '_page1_has_more', False)
        task.total_videos_backend = getattr(extractor, '_page1_total_videos', 0)
        task.videos_found = len(task.video_list)
        task.cursors = [0, task.cursor] if task.cursor else [0]
        task.sign_fn_name = getattr(extractor, '_sign_fn_name', None)

    # ── Page fetching ─────────────────────────────────────────────────────

    async def fetch_page(self, task_id: str, page_num: int) -> list:
        task = self._tasks.get(task_id)
        if not task:
            return []
        if page_num == 1:
            return task.video_list[:18]
        if page_num in task.loaded_pages:
            return task.loaded_pages[page_num]

        try:
            repo = AsyncVideoRepository()
            cached = await repo.get_task_page(task_id, task.user_id, page_num)
            await repo.close()
            if cached and cached.video_json:
                videos = json.loads(cached.video_json)
                task.loaded_pages[page_num] = videos
                task.has_more = cached.has_more
                return videos
        except Exception as e:
            logger.warning("DB cache miss page %d: %s", page_num, e)

        while len(task.cursors) < page_num:
            next_p = len(task.cursors)
            cursor = task.cursors[next_p - 1] if next_p > 0 and next_p - 1 < len(task.cursors) else 0
            if not cursor:
                break
            r = await self._fetch_and_cache_page(task_id, next_p, cursor)
            if r is None:
                break

        cursor_idx = page_num - 1
        cursor = task.cursors[cursor_idx] if cursor_idx < len(task.cursors) else 0
        if cursor:
            await self._fetch_and_cache_page(task_id, page_num, cursor)
        return task.loaded_pages.get(page_num, [])

    async def _fetch_and_cache_page(self, task_id: str, page_num: int, cursor: int = 0) -> list:
        task = self._tasks.get(task_id)
        if not task or not task.url_template:
            return None
        if not cursor:
            cursor_idx = page_num - 1
            cursor = task.cursors[cursor_idx] if cursor_idx < len(task.cursors) else 0
            if not cursor:
                return None

        new_url = re.sub(r"max_cursor=\d+", "max_cursor=" + str(cursor), task.url_template)
        logger.info("PAGE FETCH: page=%d cursor=%d", page_num, cursor)

        if not task.page:
            logger.warning("Page %d: no kept-alive page", page_num)
            return None

        try:
            js_code = (
                "async () => { const resp = await fetch('" + new_url +
                "', {credentials: 'include'}); const text = await resp.text();"
                " return JSON.stringify({status: resp.status, ok: resp.ok, body: text}); }"
            )
            raw = await task.page.evaluate(js_code)
            fetch_result = json.loads(raw) if isinstance(raw, str) else raw
            logger.info("FETCH RESULT: status=%d ok=%s body_len=%d",
                        fetch_result.get("status", -1), fetch_result.get("ok", False),
                        len(fetch_result.get("body", "")))
            if not fetch_result.get("ok"):
                logger.warning("Page %d: HTTP %d", page_num, fetch_result.get("status", -1))
                return None
            body = fetch_result.get("body", "")
            if not body or not body.strip():
                logger.warning("Page %d: empty body", page_num)
                return None

            result = json.loads(body)
            aweme_list = result.get("aweme_list", [])
            if not aweme_list:
                logger.info("Page %d: empty aweme_list", page_num)
                return None

            videos_data = []
            for aweme in aweme_list:
                try:
                    vi = BaseExtractor._parse_video(aweme)
                    vd = {
                        "id": vi.video_id, "title": vi.title, "cover": vi.cover_url,
                        "likes": vi.like_count, "comments": vi.comment_count,
                        "shares": vi.share_count, "collects": getattr(vi, "collect_count", 0),
                        "views": vi.view_count, "duration": vi.formatted_duration,
                        "author": vi.author.nickname if vi.author else "", "status": "pending",
                    }
                    videos_data.append(vd)
                except Exception as e:
                    logger.error("Parse err: %s", e)

            next_cursor = result.get("max_cursor", 0)
            hm = result.get("has_more", 0)
            while len(task.cursors) <= page_num:
                task.cursors.append(0)
            task.cursors[page_num] = next_cursor
            task.has_more = bool(hm)
            task.loaded_pages[page_num] = videos_data
            task.videos_found = max(
                task.videos_found,
                len(task.video_list) + sum(len(v) for v in task.loaded_pages.values()),
            )

            try:
                repo = AsyncVideoRepository()
                await repo.upsert_task_page(
                    task_id=task_id, user_id=task.user_id, page_num=page_num,
                    cursor=cursor, next_cursor=next_cursor, has_more=bool(hm),
                    video_json=json.dumps(videos_data, ensure_ascii=False),
                    total_videos=task.videos_found,
                )
                await repo.close()
            except Exception as e:
                logger.warning("DB cache error: %s", e)

            logger.info("Page %d: got %d videos (has_more=%s)", page_num, len(videos_data), hm)
            return videos_data
        except Exception as e:
            logger.error("Fetch page %d failed: %s", page_num, e, exc_info=True)
            return None

    # ── Background sync ───────────────────────────────────────────────────

    async def _sync_cached_task(self, task_id: str, url: str):
        task = self._tasks.get(task_id)
        if not task:
            return
        await self._ws.broadcast(task_id, {"type": "sync_check"})
        logger.info("Sync: checking %s for changes...", url)
        try:
            session = await self._get_session()
            page = await session.get_page()
            captured = []

            async def on_resp(resp):
                if resp.ok and "aweme/v1/web/aweme/post" in resp.url:
                    try:
                        captured.append(await resp.json())
                    except Exception:
                        pass

            page.on("response", on_resp)
            await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            await asyncio.sleep(1.5)
            await page.close()

            if not captured:
                logger.info("Sync: no API response, skipping")
                return

            result = captured[0]
            aweme_list = result.get("aweme_list", [])
            mc = result.get("max_cursor", 0)
            hm = result.get("has_more", 0)

            server_video_ids = {str(aw.get("aweme_id", "")) for aw in aweme_list}
            cached_video_ids = {v.get("id", "") for v in task.video_list}

            needs_reload = bool(
                hm or mc
                or not server_video_ids.issubset(cached_video_ids)
                or len(server_video_ids) != len(cached_video_ids)
            )

            if needs_reload and task.source == "cache":
                await self._ws.broadcast(task_id, {"type": "sync_refetch"})
                logger.info("Sync: data changed on server, re-fetching all pages...")
                task.video_list = []
                task.status = "listing"

                from douyin_downloader.rate_limiter import AdaptiveRateLimiter
                from douyin_downloader.extractors.factory import create_extractor
                from douyin_downloader.url_parser import get_page_url, parse

                parsed = parse(url)
                page_url_str = get_page_url(parsed)
                fresh_page = await session.get_page()

                rate_limiter = AdaptiveRateLimiter(
                    rate=0.5, burst=3, min_delay=2.0, max_delay=5.0,
                )
                extractor = create_extractor(
                    page_type=parsed.page_type, page=fresh_page,
                    config=self._config, rate_limiter=rate_limiter,
                    browser_context=session.context,
                )
                task.video_list = []
                async for video_info in extractor.extract():
                    vd = {
                        "id": video_info.video_id, "title": video_info.title,
                        "cover": video_info.cover_url, "likes": video_info.like_count,
                        "comments": video_info.comment_count, "shares": video_info.share_count,
                        "collects": getattr(video_info, 'collect_count', 0),
                        "views": video_info.view_count,
                        "duration": video_info.formatted_duration,
                        "author": video_info.author.nickname if video_info.author else "",
                        "status": "pending",
                    }
                    task.video_list.append(vd)
                    task.videos_found = len(task.video_list)

                task.source = "api"
                task.synced = True
                task.status = "selecting"
                await self._store_pagination_state(task_id, extractor)
                task.page = extractor._page

                try:
                    repo = AsyncVideoRepository()
                    await repo.update_task_status(task_id, "selecting",
                                                  videos_found=task.videos_found)
                    await repo.close()
                except Exception as e:
                    logger.warning("Sync: DB update failed: %s", e)
                logger.info("Sync complete: %d videos from API", task.videos_found)
            else:
                task.synced = True
                await self._ws.broadcast(task_id, {
                    "type": "sync_done", "count": task.videos_found,
                })
                logger.info("Sync: cached data is still fresh (%d videos)",
                            len(cached_video_ids))
        except Exception as e:
            logger.warning("Sync failed: %s", e)
