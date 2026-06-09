"""
Task executor mixin — task creation, execution, downloading.
"""

import asyncio
import logging
import time
import uuid
from pathlib import Path
from typing import Optional

from douyin_downloader.config import Settings
from douyin_downloader.database import VideoRecord
from douyin_downloader.database_async import AsyncVideoRepository
from douyin_downloader.downloader import VideoDownloader
from douyin_downloader.extractors.base import BaseExtractor
from douyin_downloader.extractors.factory import create_extractor
from douyin_downloader.models import PageType, VideoInfo
from douyin_downloader.rate_limiter import AdaptiveRateLimiter
from douyin_downloader.session_manager import SessionManager
from douyin_downloader.url_parser import get_page_url, parse as parse_url

from web.task_state import TaskState
from web.ws_manager import WebSocketManager

logger = logging.getLogger(__name__)


class ExecutorMixin:
    """Provides task execution methods. Mixed into TaskManager."""

    # ── Session ───────────────────────────────────────────────────────────

    async def _get_session(self) -> SessionManager:
        if self._session is None:
            cookies_dir = str(self._downloads_dir / "cookies")
            self._config.anti_block.cookies_dir = cookies_dir
            self._session = SessionManager(self._config)
            await self._session.start()
            logger.info("Shared browser session started")
        return self._session

    # ── Task lifecycle ────────────────────────────────────────────────────

    async def create_task(self, url: str, user_id: str = "", download: bool = True,
                          max_videos: int = 0,
                          download_dir: Optional[str] = None) -> str:
        task_id = uuid.uuid4().hex[:12]
        task = TaskState(task_id=task_id, url=url, status="pending",
                         user_id=user_id, download_enabled=download,
                         max_videos=max_videos,
                         download_dir=download_dir or "",
                         created_at=time.time())
        self._tasks[task_id] = task
        asyncio.create_task(self._run_task(task_id))
        return task_id

    def get_task(self, task_id: str) -> Optional[TaskState]:
        return self._tasks.get(task_id)

    def get_all_tasks(self) -> list[dict]:
        return [t.to_dict() for t in sorted(
            self._tasks.values(), key=lambda t: t.created_at, reverse=True,
        )]

    async def get_all_tasks_async(self, user_id: str = "") -> list[dict]:
        result = self.get_all_tasks()
        try:
            repo = AsyncVideoRepository()
            if user_id:
                db_tasks = await repo.get_recent_tasks_by_user(user_id, limit=50)
            else:
                db_tasks = await repo.get_recent_tasks(limit=50)
            await repo.close()
            existing_ids = {t.get("task_id") for t in result}
            for t in db_tasks:
                if t.task_id not in existing_ids:
                    result.append({
                        "task_id": t.task_id, "url": t.url,
                        "page_type": t.page_type or "",
                        "status": t.status or "completed",
                        "videos_found": t.videos_found or 0,
                        "videos_downloaded": t.videos_downloaded or 0,
                        "videos_failed": t.videos_failed or 0,
                        "error": t.error or "",
                        "created_at": t.created_at.timestamp() if t.created_at else 0,
                        "finished_at": t.finished_at.timestamp() if t.finished_at else 0,
                        "elapsed": (
                            t.finished_at.timestamp() - t.created_at.timestamp()
                        ) if t.created_at and t.finished_at else 0,
                    })
        except Exception as e:
            logger.warning("Failed to load DB tasks: %s", e)
        return result

    # ── Task runner (the big one) ─────────────────────────────────────────

    async def _run_task(self, task_id: str):
        task = self._tasks.get(task_id)
        if not task:
            return
        task.status = "listing"
        try:
            try:
                repo = AsyncVideoRepository()
                await repo.create_task(task_id=task_id, user_id=task.user_id,
                                       url=task.url, page_type="", status="listing")
                await repo.close()
            except Exception as e:
                logger.warning("Failed to create task in DB: %s", e)

            parsed = parse_url(task.url)
            task.page_type = parsed.page_type.name
            task.douyin_sec_uid = (parsed.identifier
                                   if parsed.page_type == PageType.USER_PROFILE else "")
            async with self._session_lock:
                session = await self._get_session()
                if parsed.page_type == PageType.SHORT_LINK:
                    resolved = await session.resolve_short_link(parsed.original_url)
                    parsed = parse_url(resolved)
                    task.page_type = parsed.page_type.name
                try:
                    repo2 = AsyncVideoRepository()
                    await repo2.update_task_status(task_id, task.user_id, "listing")
                    await repo2.close()
                except Exception:
                    pass
                await self._ws.send_task_started(task_id, parsed.page_type.name, task.url)
                page_url = get_page_url(parsed)
                page = await session.get_page()

                # ── Attach API response capture BEFORE first navigation ──
                captured_responses: list[dict] = []
                async def _capture_api(resp):
                    url = resp.url
                    if resp.ok and (
                        "aweme/v1/web/aweme/detail" in url
                        or "aweme/v1/web/aweme/post" in url
                        or "web/api/v2/aweme/iteminfo" in url
                        or "aweme/v1/web/user/profile" in url
                        or "aweme/v1/web/search/item" in url
                        or "aweme/v1/web/general/search" in url
                    ):
                        try:
                            data = await resp.json()
                            captured_responses.append(data)
                        except Exception:
                            pass
                page.on("response", _capture_api)

                # Use "commit" instead of "domcontentloaded" — fires as soon as
                # the HTTP response arrives, without waiting for JS/DOM parsing
                # which Douyin may stall on datacenter IPs.
                try:
                    await page.goto(page_url, wait_until="commit", timeout=30000)
                except Exception:
                    pass  # navigation may fail but page may already be loading
                await asyncio.sleep(3)
                await self._ws.send_log(task_id, "Page loaded")
                await self._ws.send_log(task_id, "Page loaded")
                rate_limiter = AdaptiveRateLimiter(
                    rate=0.5, burst=3, min_delay=2.0, max_delay=5.0,
                )
                extractor = create_extractor(
                    page_type=parsed.page_type, page=page, config=self._config,
                    rate_limiter=rate_limiter, browser_context=session.context,
                )
                task.status = "listing"

                if parsed.page_type == PageType.SINGLE_VIDEO:
                    video_id = parsed.identifier
                    from douyin_downloader.direct_api import (
                        DouyinDirectAPI, cookies_from_playwright_context,
                    )
                    video_info = None
                    try:
                        cookies = await cookies_from_playwright_context(session.context)
                        api = DouyinDirectAPI(cookies=cookies)
                        video_info = await api.fetch_video_info(video_id)
                        await api.close()
                    except Exception as e:
                        logger.warning("Direct API failed: %s", e)

                    if not video_info:
                        # ── Use pre-captured API responses from first navigation ──
                        for resp_data in captured_responses:
                            aweme = resp_data.get("aweme_detail", {})
                            if aweme and aweme.get("aweme_id") and str(aweme.get("aweme_id")) == video_id:
                                video_info = BaseExtractor._parse_video(aweme)
                                logger.info("Extracted video from captured API response")
                                break
                            for item in resp_data.get("item_list", []):
                                if item.get("aweme_id") and str(item.get("aweme_id")) == video_id:
                                    video_info = BaseExtractor._parse_video(item)
                                    break

                    if video_info and video_info.video_id:
                        vd = {
                            "id": str(video_info.video_id),
                            "title": video_info.title,
                            "cover": video_info.cover_url,
                            "likes": video_info.like_count,
                            "comments": video_info.comment_count,
                            "shares": video_info.share_count,
                            "collects": video_info.collect_count,
                            "views": video_info.view_count,
                            "duration": video_info.formatted_duration,
                            "author": (video_info.author.nickname
                                       if video_info.author else ""),
                            "status": "pending",
                        }
                        try:
                            repo_sv = AsyncVideoRepository()
                            await repo_sv.upsert_video_from_douyin(
                                video_info, task.user_id, task_id,
                            )
                            await repo_sv.close()
                        except Exception as e:
                            logger.debug("DB save skipped: %s", e)
                    else:
                        vd = {
                            "id": video_id, "title": "(未能获取视频信息)",
                            "cover": "", "likes": 0, "comments": 0,
                            "shares": 0, "collects": 0, "views": 0,
                            "duration": "", "author": "", "status": "pending",
                        }
                    task.video_list = [vd]
                    task.videos_found = 1
                    await self._ws.send_video_found(task_id, vd)
                else:
                    # ── Cache pre-load for USER_PROFILE ──────────────────
                    sec_uid = (parsed.identifier
                               if parsed.page_type == PageType.USER_PROFILE else "")
                    if sec_uid and task.user_id:
                        try:
                            repo3 = AsyncVideoRepository()
                            cached_videos = await repo3.get_cached_videos_by_author(
                                sec_uid, task.user_id, limit=500,
                            )
                            await repo3.close()
                            if cached_videos:
                                for cv in cached_videos:
                                    local_path = cv.local_path or ""
                                    vd = {
                                        "id": cv.video_id, "title": cv.title or "",
                                        "cover": cv.cover_url or "",
                                        "likes": cv.like_count or 0,
                                        "comments": cv.comment_count or 0,
                                        "shares": cv.share_count or 0,
                                        "collects": cv.collect_count or 0,
                                        "views": cv.view_count or 0,
                                        "duration": "",
                                        "author": cv.author_nickname or "",
                                        "status": "downloaded" if local_path else "pending",
                                        "file_path": local_path, "_cached": True,
                                    }
                                    task.video_list.append(vd)
                                task.videos_found = len(task.video_list)
                                for vd in task.video_list[:50]:
                                    await self._ws.send_video_found(task_id, vd)
                                await self._ws.broadcast(task_id, {
                                    "type": "list_ready",
                                    "count": task.videos_found,
                                    "has_more": True,
                                    "total_videos_backend": len(cached_videos),
                                    "source": "cache",
                                })
                                await self._ws.send_log(
                                    task_id,
                                    f"从缓存加载了 {len(cached_videos)} 个视频，正在同步最新数据...",
                                )
                                task.source = "cache"
                        except Exception as e:
                            logger.warning("Cache pre-load failed: %s", e)

                    # ── Pre-load downloaded IDs from DB ──────────────────
                    downloaded_ids: set[str] = set()
                    try:
                        repo_dl = AsyncVideoRepository()
                        await repo_dl._ensure_session()
                        from sqlalchemy import select
                        stmt = select(
                            VideoRecord.video_id, VideoRecord.local_path,
                        ).filter(
                            VideoRecord.user_id == task.user_id,
                            VideoRecord.local_path != "",
                        )
                        result = await repo_dl._session.execute(stmt)
                        rows = result.all()
                        downloaded_ids = {r[0] for r in rows}
                        await repo_dl.close()
                    except Exception as e:
                        logger.debug("Downloaded check skipped: %s", e)

                    # ── Extract from Douyin ──────────────────────────────
                    extracted_videos = []
                    async for video_info in extractor.extract():
                        vid = video_info.video_id
                        existing_idx = None
                        for i, vd in enumerate(task.video_list):
                            if vd.get("id") == vid:
                                existing_idx = i
                                break
                        is_downloaded = vid in downloaded_ids
                        vd = {
                            "id": vid, "title": video_info.title,
                            "cover": video_info.cover_url,
                            "likes": video_info.like_count,
                            "comments": video_info.comment_count,
                            "shares": video_info.share_count,
                            "collects": getattr(video_info, 'collect_count', 0),
                            "views": video_info.view_count,
                            "duration": video_info.formatted_duration,
                            "author": (video_info.author.nickname
                                       if video_info.author else ""),
                            "status": "downloaded" if is_downloaded else "pending",
                            "file_path": "",
                        }
                        if is_downloaded:
                            for r_id, r_path in rows:
                                if r_id == vid:
                                    vd["file_path"] = r_path or ""
                                    break
                        if existing_idx is not None:
                            old = task.video_list[existing_idx]
                            vd["file_path"] = old.get("file_path", "")
                            vd["status"] = old.get("status", "pending")
                            vd["_cached"] = True
                            task.video_list[existing_idx] = vd
                        else:
                            task.video_list.append(vd)
                            task.videos_found = len(task.video_list)
                            await self._ws.send_video_found(task_id, vd)
                        extracted_videos.append(video_info)
                        if task.max_videos > 0 and task.videos_found >= task.max_videos:
                            break

                    if extracted_videos:
                        try:
                            repo4 = AsyncVideoRepository()
                            for vi in extracted_videos:
                                await repo4.upsert_video_from_douyin(
                                    vi, task.user_id, task_id,
                                )
                            await repo4.close()
                        except Exception as e:
                            logger.warning("Batch DB upsert failed: %s", e)

                await self._store_pagination_state(task_id, extractor)
                task.page = extractor._page
                task.status = "selecting"
                await self._ws.send_log(task_id, f"Found {task.videos_found} videos")
                await self._ws.broadcast(task_id, {
                    "type": "list_ready", "count": task.videos_found,
                    "has_more": task.has_more,
                    "total_videos_backend": task.total_videos_backend,
                })
                await session.save_cookies()
        except Exception as e:
            logger.error("Task %s failed: %s", task_id, e, exc_info=True)
            task.status = "failed"
            task.error = str(e)
            task.finished_at = time.time()
            await self._ws.send_task_failed(task_id, str(e))

    # ── Download ──────────────────────────────────────────────────────────

    async def run_download(self, task_id: str, selected_ids: list[str],
                           skip_downloaded: bool = True):
        task = self._tasks.get(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")

        task.status = "downloading"
        session = await self._get_session()
        douyin_dir = task.douyin_sec_uid or "singles"
        download_dir = self._downloads_dir / task.user_id / douyin_dir
        download_dir.mkdir(parents=True, exist_ok=True)

        all_videos = list(task.video_list)
        for page_vids in task.loaded_pages.values():
            all_videos.extend(page_vids)

        selected_ids_set = set(selected_ids)
        selected = [v for v in all_videos if v.get("id") in selected_ids_set]
        if not selected:
            raise ValueError(
                f"No matching videos found for download "
                f"(selected={len(selected_ids)}, available={len(all_videos)})"
            )

        try:
            repo = AsyncVideoRepository()
            downloaded_ids: set[str] = set()
            if task.user_id:
                await repo._ensure_session()
                from sqlalchemy import select
                stmt = select(
                    VideoRecord.video_id,
                ).filter(
                    VideoRecord.user_id == task.user_id,
                    VideoRecord.local_path != "",
                )
                result = await repo._session.execute(stmt)
                downloaded_ids = {r[0] for r in result.all()}
            await repo.close()
        except Exception as e:
            logger.warning("Failed to check downloaded videos: %s", e)
            downloaded_ids = set()

        skipped = 0
        to_download = []
        for vd in selected:
            vid = vd["id"]
            if skip_downloaded and vid in downloaded_ids:
                vd["status"] = "downloaded"
                dl_url = f"/downloads/{task.user_id}/{douyin_dir}/{vd.get('file_path', '').split('/')[-1] or vid}.mp4"
                vd["download_url_http"] = dl_url
                await self._ws.broadcast(task_id, {
                    "type": "download_progress",
                    "video_id": vid,
                    "status": "downloaded",
                    "download_url_http": dl_url,
                })
                skipped += 1
            else:
                to_download.append(vd)

        if skipped > 0:
            logger.info("Skipped %d already-downloaded videos", skipped)

        success = skipped
        failed = 0

        for vd in to_download:
            vid = vd["id"]
            await self._ws.send_download_progress(task_id, vid, "downloading")
            try:
                page = await session.get_page()
                video_url = f"https://www.douyin.com/video/{vid}"
                captured = []

                async def on_resp(resp):
                    if resp.ok and "aweme/v1/web/aweme/detail" in resp.url:
                        try:
                            captured.append(await resp.json())
                        except Exception:
                            pass

                page.on("response", on_resp)
                try:
                    await page.goto(video_url, wait_until="domcontentloaded", timeout=20000)
                    await asyncio.sleep(2)
                except Exception as e:
                    logger.warning("Page load failed for %s: %s", vid, e)
                finally:
                    await page.close()

                download_url = ""
                full_video_info = None
                for resp_data in captured:
                    aweme = resp_data.get("aweme_detail", {})
                    if not aweme:
                        continue
                    video_data = aweme.get("video", {})
                    download_url = BaseExtractor._get_best_video_url(video_data)
                    if download_url:
                        full_video_info = BaseExtractor._parse_video(aweme)
                        # Update vd with fresh data from detail page
                        if full_video_info:
                            vd["title"] = full_video_info.title or vd.get("title", "")
                            vd["cover"] = full_video_info.cover_url or vd.get("cover", "")
                            vd["likes"] = full_video_info.like_count
                            vd["comments"] = full_video_info.comment_count
                            vd["shares"] = full_video_info.share_count
                            vd["collects"] = full_video_info.collect_count
                            vd["views"] = full_video_info.view_count
                            vd["author"] = (full_video_info.author.nickname
                                            if full_video_info.author else "")
                        break

                if not download_url:
                    logger.warning("No download URL for %s", vid)
                    vd["status"] = "failed"
                    await self._ws.send_download_progress(task_id, vid, "failed")
                    failed += 1
                    continue

                import aiohttp
                author = vd.get('author', 'unknown')
                title = vd.get('title', vid)
                from douyin_downloader.downloader import sanitize_filename
                base_name = sanitize_filename(f"{author} - {title} - {vid}")

                headers = {
                    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                   "AppleWebKit/537.36"),
                    "Referer": "https://www.douyin.com/",
                }
                timeout_http = aiohttp.ClientTimeout(total=120)
                async with aiohttp.ClientSession(timeout=timeout_http) as http:
                    async with http.get(download_url, headers=headers) as resp:
                        if resp.status != 200:
                            raise Exception(f"HTTP {resp.status}")
                        ct = resp.headers.get("Content-Type", "")
                        ext_map = {
                            "video/mp4": ".mp4", "video/webm": ".webm",
                            "video/quicktime": ".mov", "video/x-msvideo": ".avi",
                        }
                        ext = ".mp4"
                        for mime, e in ext_map.items():
                            if mime in ct:
                                ext = e
                                break

                        filename = f"{base_name}{ext}"
                        filepath = download_dir / filename
                        counter = 2
                        while filepath.exists():
                            filename = f"{base_name}({counter}){ext}"
                            filepath = download_dir / filename
                            counter += 1

                        with open(filepath, "wb") as f:
                            async for chunk in resp.content.iter_chunked(1024 * 1024):
                                f.write(chunk)

                vd["file_path"] = str(filepath)
                vd["status"] = "downloaded"
                dl_url = f"/downloads/{task.user_id}/{douyin_dir}/{filename}"
                vd["download_url_http"] = dl_url
                await self._ws.broadcast(task_id, {
                    "type": "download_progress",
                    "video_id": vid,
                    "status": "downloaded",
                    "download_url_http": dl_url,
                })
                success += 1
                logger.info("Downloaded: %s", filename)

                try:
                    repo2 = AsyncVideoRepository()
                    await repo2.mark_video_downloaded(vid, task.user_id, str(filepath))
                    # Also update stats from detail page (includes view_count)
                    if full_video_info:
                        full_video_info.local_path = str(filepath)
                        await repo2.upsert_video_from_douyin(
                            full_video_info, task.user_id, task_id,
                        )
                    await repo2.close()
                except Exception as e:
                    logger.warning("Failed to update download status: %s", e)

            except Exception as e:
                logger.error("Download failed for %s: %s", vid, e)
                vd["status"] = "failed"
                await self._ws.send_download_progress(task_id, vid, "failed")
                failed += 1

        task.videos_downloaded = success
        task.videos_failed = failed
        task.status = "completed"
        task.finished_at = time.time()
        await self._ws.send_task_completed(task_id, {
            "videos_found": task.videos_found,
            "videos_downloaded": success,
            "videos_failed": failed,
            "skipped": skipped,
        })
        logger.info("Download complete: %d success, %d failed, %d skipped",
                     success - skipped, failed, skipped)

    # ── Login / Shutdown ──────────────────────────────────────────────────

    async def login(self) -> bool:
        session = await self._get_session()
        async with self._session_lock:
            return await session.login_with_qrcode()

    async def shutdown(self):
        if self._session:
            await self._session.stop()
            self._session = None
            logger.info("Shared browser session stopped")
