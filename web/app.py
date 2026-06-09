"""
FastAPI web application for the Douyin Video Downloader.

Run with:
    cd douyin-downloader
    python -m web.app
    # or
    uvicorn web.app:app --host 0.0.0.0 --port 8000
"""

import asyncio
import logging
import hashlib
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# Ensure project root and src/ are importable
_project_root = Path(__file__).resolve().parent.parent
_src_dir = _project_root / "src"
for p in (str(_src_dir), str(_project_root)):
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI, HTTPException, Query, WebSocket, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from douyin_downloader.config import Settings, load_config

from douyin_downloader.anti_block.proxy_manager import ProxyManager

from web.auth import router as auth_router
from web.logger import get_recent_logs, get_log_stats, setup_logging
from web.middleware import UserMiddleware
from web.task_manager import TaskManager
from web.ws_manager import WebSocketManager

# ── Logging ─────────────────────────────────────────────────────────────────

LOG_DIR = setup_logging(
    log_dir=str(Path(__file__).resolve().parent / "logs"),
    console_level="INFO",
    file_level="DEBUG",
)
logger = logging.getLogger("web")

# ── FastAPI app ─────────────────────────────────────────────────────────────

app = FastAPI(
    title="Douyin Video Downloader",
    description="抖音视频解析下载器 — Web 版",
    version="0.2.0",
)

# ── Global managers ─────────────────────────────────────────────────────────

# Try loading from config.yaml first, fallback to defaults
_config_path = Path(__file__).resolve().parent.parent / "config.yaml"
if _config_path.exists():
    config = load_config(str(_config_path))
    logger.info("Loaded config from %s", _config_path)
else:
    config = Settings()
    logger.info("No config.yaml found, using defaults")
config.browser.headless = True
config.output.directory = str(
    Path(__file__).resolve().parent / "downloads" / "tasks"
)

ws_manager = WebSocketManager()
task_manager = TaskManager(config, ws_manager)

# Static downloads directory (user-specific video files)
_downloads_root = Path(__file__).resolve().parent / "downloads"
_downloads_root.mkdir(exist_ok=True)

# ── Middleware ─────────────────────────────────────────────────────────────

app.add_middleware(UserMiddleware)

# ── Auth routes ────────────────────────────────────────────────────────────

app.include_router(auth_router)

# ── Static files ────────────────────────────────────────────────────────────

static_dir = Path(__file__).resolve().parent / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


# ── Request models ──────────────────────────────────────────────────────────

class CreateTaskRequest(BaseModel):
    url: str = Field(..., description="Douyin URL to process")
    download: bool = Field(default=True, description="Download video files")
    max_videos: int = Field(
        default=0, ge=0, description="Max videos (0=unlimited)"
    )
    download_dir: str = Field(
        default="", description="Custom video download directory (empty = default)"
    )


# ── Routes ──────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index():
    """Serve the main page with cache-busting."""
    template_path = (
        Path(__file__).resolve().parent / "templates" / "index.html"
    )
    html = template_path.read_text(encoding="utf-8")
    # Add cache-busting version hash to static JS
    js_path = Path(__file__).resolve().parent / "static" / "app.js"
    if js_path.exists():
        version = hashlib.md5(js_path.read_bytes()).hexdigest()[:8]
    else:
        version = "1"
    html = html.replace(
        '<script src="/static/app.js"></script>',
        f'<script src="/static/app.js?v={version}"></script>'
    )
    return HTMLResponse(html)


def _extract_douyin_url(text: str) -> str:
    """Extract a douyin URL from mixed text. Returns the URL or raises ValueError."""
    import re
    text = text.strip()
    if not text:
        raise ValueError("请输入抖音链接")

    # Find all http/https URLs — stop at whitespace, CJK chars, or CJK punctuation
    urls = re.findall(r'https?://[^\s　-〿＀-￯一-鿿]+', text)
    if not urls:
        if "douyin.com" in text:
            raise ValueError("链接需要以 http:// 或 https:// 开头")
        raise ValueError("未找到有效的链接，请检查后重新输入")

    # Pick the first douyin URL found
    douyin_urls = [u for u in urls if "douyin.com" in u or "v.douyin.com" in u]
    if not douyin_urls:
        raise ValueError("不是抖音链接，仅支持 douyin.com 的链接")

    # Strip trailing punctuation (ASCII + CJK)
    url = douyin_urls[0].rstrip(".,;:!?)]}）】》>，。！？；：、\"'")
    return url


@app.post("/api/tasks")
async def create_task(req: CreateTaskRequest, request: Request):
    """Create a new extraction task. Accepts plain URL or mixed text with URL."""
    raw = req.url.strip()
    if not raw:
        raise HTTPException(status_code=400, detail="请输入抖音链接")

    try:
        url = _extract_douyin_url(raw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        task_id = await task_manager.create_task(
            url=url,
            user_id=request.state.user_id,
            download=req.download,
            max_videos=req.max_videos,
            download_dir=req.download_dir.strip() or None,
        )
        return {"task_id": task_id, "status": "created"}
    except Exception as e:
        logger.error(f"Failed to create task: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/tasks")
async def list_tasks(request: Request):
    """List all tasks (newest first)."""
    tasks = await task_manager.get_all_tasks_async(request.state.user_id)
    return {"tasks": tasks}


@app.get("/api/tasks/{task_id}")
async def get_task(task_id: str, request: Request):
    """Get a single task's status."""
    task = task_manager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    # Verify task belongs to requesting user
    if hasattr(task, 'user_id') and task.user_id != request.state.user_id:
        raise HTTPException(status_code=403, detail="Access denied")
    return task.to_dict()


class BatchDownloadRequest(BaseModel):
    selected_ids: list[str] = Field(..., min_length=1)
    skip_downloaded: bool = Field(default=True)


@app.post("/api/tasks/{task_id}/download/zip")
async def download_zip(task_id: str, req: BatchDownloadRequest, request: Request):
    """Package selected downloaded videos into a zip for browser download."""
    import zipfile, io
    task = task_manager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    all_videos = list(task.video_list)
    for page_vids in task.loaded_pages.values():
        all_videos.extend(page_vids)
    files, seen = [], set()
    for vd in all_videos:
        vid, fp = vd.get("id", ""), vd.get("file_path", "")
        if vid in set(req.selected_ids) and fp and vid not in seen and Path(fp).exists():
            files.append(Path(fp)); seen.add(vid)
    if not files:
        raise HTTPException(status_code=404, detail="没有找到已下载的视频文件")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for fp in files: zf.write(fp, fp.name)
    buf.seek(0)
    from fastapi.responses import StreamingResponse
    return StreamingResponse(buf, media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename=douyin_videos_{task_id[:8]}.zip"})


@app.post("/api/tasks/{task_id}/page/{page_num}")
async def fetch_task_page(task_id: str, page_num: int):
    task = task_manager.get_task(task_id)
    if not task:
        raise HTTPException(404, detail="Task not found")
    try:
        videos = await task_manager.fetch_page(task_id, page_num)
        return {"page": page_num, "videos": videos, "has_more": task.has_more, "total": task.videos_found, "count": len(videos)}
    except Exception as e:
        logger.error(f"Fetch page {page_num} failed: {e}", exc_info=True)
        raise HTTPException(500, detail=str(e))

@app.post("/api/tasks/{task_id}/sync")
async def sync_task(task_id: str):
    """Trigger a sync check for a cached task."""
    task = task_manager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    try:
        asyncio.create_task(task_manager._sync_cached_task(task_id, task.url))
        return {"status": "syncing"}
    except Exception as e:
        logger.error(f"Sync task {task_id} failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/tasks/{task_id}/download/check")
async def check_download_status(task_id: str, req: BatchDownloadRequest):
    """Check which selected videos are already downloaded (by user, across all tasks)."""
    from douyin_downloader.database_async import AsyncVideoRepository
    from sqlalchemy import select
    from douyin_downloader.database import VideoRecord

    task = task_manager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    repo = AsyncVideoRepository()
    try:
        await repo._ensure_session()
        # Check across ALL tasks for this user — not just current task
        stmt = select(VideoRecord.video_id).filter(
            VideoRecord.user_id == task.user_id,
            VideoRecord.local_path != "",
            VideoRecord.video_id.in_(req.selected_ids),
        )
        result = await repo._session.execute(stmt)
        downloaded_ids = {row[0] for row in result.all()}
        new_ids = [vid for vid in req.selected_ids if vid not in downloaded_ids]
        return {
            "total": len(req.selected_ids),
            "downloaded": len(downloaded_ids),
            "new": len(new_ids),
            "downloaded_ids": list(downloaded_ids),
            "new_ids": new_ids,
        }
    finally:
        await repo.close()


@app.post("/api/tasks/{task_id}/download")
async def batch_download(task_id: str, req: BatchDownloadRequest):
    """Start batch download for selected video IDs."""
    task = task_manager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status not in ("selecting", "completed"):
        raise HTTPException(
            status_code=400,
            detail=f"Task is in status '{task.status}', expected 'selecting'",
        )
    try:
        await task_manager.run_download(
            task_id, req.selected_ids,
            skip_downloaded=req.skip_downloaded,
        )
        return {"status": "downloading", "count": len(req.selected_ids)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/downloads/{user_id}/{douyin_user}/{filename}")
async def serve_downloaded_video(user_id: str, douyin_user: str, filename: str, request: Request):
    """Serve a downloaded video file. Only accessible to the owning user."""
    if request.state.user_id != user_id:
        raise HTTPException(status_code=403, detail="Access denied")
    filepath = _downloads_root / user_id / douyin_user / filename
    if not filepath.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(filepath, media_type="video/mp4", filename=filename)


@app.get("/api/tasks/{task_id}/videos/{filename}")
async def download_video(task_id: str, filename: str):
    """Download a single video file."""
    task = task_manager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Try to find the file path from the task's video list first
    video_path = None
    for vd in task.video_list:
        if vd.get("file_path") and vd["file_path"].endswith(filename):
            candidate = Path(vd["file_path"])
            if candidate.exists():
                video_path = candidate
                break

    # Fallback: look in the download directory configured for this task
    if video_path is None:
        if task.download_dir:
            download_dir = Path(task.download_dir)
        else:
            download_dir = Path.home() / "Downloads" / "douyin-downloader" / "videos"
        candidate = download_dir / filename
        if candidate.exists():
            video_path = candidate

    if video_path is None or not video_path.exists():
        raise HTTPException(status_code=404, detail="Video file not found")

    return FileResponse(
        video_path,
        media_type="video/mp4",
        filename=filename,
    )


# ── Copywriting Page ────────────────────────────────────────────────────────

@app.get("/copywriting", response_class=HTMLResponse)
async def copywriting_page():
    template_path = Path(__file__).resolve().parent / "templates" / "copywriting.html"
    html = template_path.read_text(encoding="utf-8")
    js_path = Path(__file__).resolve().parent / "static" / "copywriting.js"
    version = hashlib.md5(js_path.read_bytes()).hexdigest()[:8] if js_path.exists() else "1"
    html = html.replace('<script src="/static/copywriting.js"></script>',
                        f'<script src="/static/copywriting.js?v={version}"></script>')
    return HTMLResponse(html)


@app.get("/api/copywriting/videos")
async def list_downloaded_videos(request: Request, page: int = 1, size: int = 20):
    """List user's downloaded videos for copywriting extraction."""
    from douyin_downloader.database_async import AsyncVideoRepository
    from sqlalchemy import select, func
    from douyin_downloader.database import VideoRecord

    repo = AsyncVideoRepository()
    try:
        await repo._ensure_session()
        uid = request.state.user_id
        total_stmt = select(func.count()).select_from(VideoRecord).filter(
            VideoRecord.user_id == uid,
        )
        total = (await repo._session.execute(total_stmt)).scalar() or 0
        stmt = (
            select(VideoRecord)
            .filter(VideoRecord.user_id == uid)
            .order_by(VideoRecord.created_at.desc())
            .offset((page - 1) * size).limit(size)
        )
        result = await repo._session.execute(stmt)
        videos = result.scalars().all()

        def _status(v) -> str:
            if not v.local_path:
                return "pending"
            if Path(v.local_path).exists():
                return "downloaded"
            return "expired"

        def _num_or_unknown(v, val: int, field: str = "") -> str:
            if not v.author_user_id:
                return "未知"
            # view_count is not in listing API; only detail API has it
            if field == "views" and val == 0 and (v.like_count or 0) > 0:
                return "—"
            return str(val)

        return {
            "total": total,
            "page": page,
            "videos": [{
                "video_id": v.video_id,
                "title": v.title or "",
                "author": v.author_nickname or "",
                "cover_url": v.cover_url or "",
                "likes": _num_or_unknown(v, v.like_count or 0, "likes"),
                "comments": _num_or_unknown(v, v.comment_count or 0, "comments"),
                "collects": _num_or_unknown(v, v.collect_count or 0, "collects"),
                "shares": _num_or_unknown(v, v.share_count or 0, "shares"),
                "views": _num_or_unknown(v, v.view_count or 0, "views"),
                "duration": f"{v.duration_ms // 60000}:{(v.duration_ms // 1000) % 60:02d}" if v.duration_ms else "",
                "local_path": v.local_path,
                "download_status": _status(v),
            } for v in videos],
        }
    finally:
        await repo.close()


@app.post("/api/copywriting/upload")
async def upload_video_for_copywriting(request: Request):
    """Upload a video file and extract copywriting."""
    from fastapi import UploadFile
    import aiofiles
    import tempfile

    # Read raw multipart
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" not in content_type:
        raise HTTPException(status_code=400, detail="需要上传视频文件")

    form = await request.form()
    file = form.get("file")
    if not file:
        raise HTTPException(status_code=400, detail="请选择视频文件")

    # Save to temp file
    suffix = ".mp4"
    if hasattr(file, 'filename') and file.filename:
        suffix = Path(str(file.filename)).suffix or ".mp4"

    tmp_path = Path(tempfile.gettempdir()) / f"douyin_upload_{request.state.user_id[:8]}_{hashlib.md5(str(file.filename).encode()).hexdigest()[:8]}{suffix}"
    content = await file.read()
    tmp_path.write_bytes(content)

    try:
        # Check cache by file hash
        import hashlib as _hl
        content_hash = _hl.md5(content).hexdigest()
        video_id = f"upload_{content_hash[:12]}"

        from douyin_downloader.database_async import AsyncVideoRepository
        repo = AsyncVideoRepository()
        cached = await repo.get_analysis(video_id, request.state.user_id)
        if cached and cached.has_content:
            await repo.close()
            return {
                "success": True, "video_id": video_id,
                "ocr_text": cached.ocr_text, "asr_text": cached.asr_text,
                "cached": True,
            }

        from douyin_downloader.video_analyzer import analyze_video_async
        result = await analyze_video_async(tmp_path, ocr_enabled=True, asr_enabled=True)

        await repo.save_analysis(
            video_id=video_id,
            user_id=request.state.user_id,
            task_id=None,
            video_path=str(tmp_path),
            ocr_text=result.ocr_text,
            asr_text=result.asr_text,
        )
        await repo.close()

        return {
            "success": True,
            "video_id": video_id,
            "ocr_text": result.ocr_text,
            "asr_text": result.asr_text,
        }
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


# ── History Page ─────────────────────────────────────────────────────────────

@app.get("/history", response_class=HTMLResponse)
async def history_page():
    """Serve the history page with cache-busting."""
    template_path = (
        Path(__file__).resolve().parent / "templates" / "history.html"
    )
    html = template_path.read_text(encoding="utf-8")
    js_path = Path(__file__).resolve().parent / "static" / "history.js"
    if js_path.exists():
        version = hashlib.md5(js_path.read_bytes()).hexdigest()[:8]
    else:
        version = "1"
    html = html.replace(
        '<script src="/static/history.js"></script>',
        f'<script src="/static/history.js?v={version}"></script>'
    )
    return HTMLResponse(html)


# ── WebSocket ───────────────────────────────────────────────────────────────

@app.websocket("/ws/{task_id}")
async def websocket_endpoint(websocket: WebSocket, task_id: str):
    """WebSocket endpoint for real-time task progress."""
    task = task_manager.get_task(task_id)
    if not task:
        await websocket.close(code=4004, reason="Task not found")
        return

    await ws_manager.connect(task_id, websocket)

    # Send current task state immediately
    await websocket.send_json({
        "type": "task_state",
        "state": task.to_dict(),
    })

    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text("pong")
    except Exception:
        pass
    finally:
        ws_manager.disconnect(task_id, websocket)


# ── Login ───────────────────────────────────────────────────────────────────

_login_status = {"logged_in": False, "message": "未登录"}


@app.get("/api/login/status")
async def login_status():
    """Check if currently logged in to Douyin."""
    return _login_status


@app.post("/api/login")
async def start_login():
    """
    Start login flow — opens a visible browser window for the user
    to log in to Douyin directly.
    """
    global _login_status
    try:
        session = await task_manager._get_session()
        result = await session.start_visible_login()

        _login_status = {"logged_in": False, "message": "等待登录..."}
        return result
    except Exception as e:
        logger.error(f"Login error: {e}", exc_info=True)
        return {"success": False, "message": str(e)}


@app.post("/api/login/check")
async def check_login():
    """Check if login has completed."""
    global _login_status
    try:
        session = await task_manager._get_session()
        result = await session.check_login_complete()

        _login_status = result
        return result
    except Exception as e:
        return {"logged_in": False, "message": str(e)}


# ── Logs ────────────────────────────────────────────────────────────────────

@app.get("/api/logs")
async def view_logs(
    count: int = Query(default=100, ge=10, le=500),
    level: Optional[str] = Query(default=None, pattern="^(DEBUG|INFO|WARNING|ERROR)$"),
):
    """Get recent log entries (JSON)."""
    return {
        "stats": get_log_stats(),
        "entries": get_recent_logs(count, level),
    }


@app.get("/api/logs/raw")
async def view_logs_raw():
    """Get the full app.log file as plain text."""
    log_file = LOG_DIR / "app.log"
    if not log_file.exists():
        return PlainTextResponse("(no logs yet)")
    content = log_file.read_text(encoding="utf-8")
    # Return last 500 lines max
    lines = content.splitlines()
    return PlainTextResponse("\n".join(lines[-500:]))


@app.get("/api/logs/errors")
async def view_error_logs():
    """Get the error log file as plain text."""
    log_file = LOG_DIR / "error.log"
    if not log_file.exists():
        return PlainTextResponse("(no errors)")
    content = log_file.read_text(encoding="utf-8")
    lines = content.splitlines()
    return PlainTextResponse("\n".join(lines[-300:]))


# ── Video Analysis ──────────────────────────────────────────────────────────

@app.get("/api/tasks/{task_id}/analysis")
async def get_task_analysis(task_id: str, request: Request):
    """Get content analysis results (OCR + ASR) for all videos in a task."""
    from douyin_downloader.database_async import AsyncVideoRepository
    repo = AsyncVideoRepository()
    try:
        analyses = await repo.get_analyses_by_task(task_id, request.state.user_id)
        return {
            "task_id": task_id,
            "count": len(analyses),
            "results": [a.to_dict() for a in analyses],
        }
    finally:
        await repo.close()


@app.post("/api/videos/{video_id}/analyze")
async def analyze_video(video_id: str, request: Request):
    """Run OCR + ASR analysis on a video. Uses cache if available."""
    from douyin_downloader.database_async import AsyncVideoRepository
    from douyin_downloader.database import VideoRecord
    from sqlalchemy import select
    import aiohttp
    import asyncio as _asyncio

    repo = AsyncVideoRepository()
    try:
        # Check cache first
        cached = await repo.get_analysis(video_id, request.state.user_id)
        if cached and cached.has_content:
            logger.info("Returning cached analysis for %s", video_id)
            return cached.to_dict()

        await repo._ensure_session()
        stmt = select(VideoRecord).filter_by(
            video_id=video_id, user_id=request.state.user_id,
        ).order_by(VideoRecord.created_at.desc())
        result = await repo._session.execute(stmt)
        record = result.scalars().first()
        await repo.close()

        local_path = record.local_path if record else ""
        need_download = not local_path or not Path(local_path).exists()

        # ── Auto-download if needed ──────────────────────────────────
        if need_download:
            session = await task_manager._get_session()
            page = await session.get_page()
            captured = []

            async def _on_resp(resp):
                if resp.ok and "aweme/v1/web/aweme/detail" in resp.url:
                    try:
                        captured.append(await resp.json())
                    except Exception:
                        pass

            page.on("response", _on_resp)
            try:
                await page.goto(
                    f"https://www.douyin.com/video/{video_id}",
                    wait_until="domcontentloaded", timeout=20000,
                )
                await _asyncio.sleep(2)
            except Exception as e:
                logger.warning("Video page load: %s", e)
            finally:
                await page.close()

            download_url = ""
            title = ""
            for resp_data in captured:
                aweme = resp_data.get("aweme_detail", {})
                if aweme and aweme.get("aweme_id"):
                    video_data = aweme.get("video", {})
                    from douyin_downloader.extractors.base import BaseExtractor
                    download_url = BaseExtractor._get_best_video_url(video_data)
                    title = aweme.get("desc", "") or video_id
                    if download_url:
                        break

            if not download_url:
                raise HTTPException(status_code=400, detail="无法获取视频下载地址，请稍后重试")

            download_dir = Path.home() / "Downloads" / "douyin-downloader" / "videos"
            download_dir.mkdir(parents=True, exist_ok=True)
            from douyin_downloader.downloader import sanitize_filename
            base_name = sanitize_filename(f"auto - {title}")
            filepath = download_dir / f"{base_name}.mp4"

            counter = 2
            while filepath.exists():
                filepath = download_dir / f"{base_name}({counter}).mp4"
                counter += 1

            headers = {
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
                "Referer": "https://www.douyin.com/",
            }
            timeout_http = aiohttp.ClientTimeout(total=120)
            async with aiohttp.ClientSession(timeout=timeout_http) as http:
                async with http.get(download_url, headers=headers) as resp:
                    if resp.status != 200:
                        raise HTTPException(status_code=400, detail=f"下载失败: HTTP {resp.status}")
                    with open(filepath, "wb") as f:
                        async for chunk in resp.content.iter_chunked(1024 * 1024):
                            f.write(chunk)

            local_path = str(filepath)
            # Save download record
            try:
                from douyin_downloader.models import VideoInfo
                repo3 = AsyncVideoRepository()
                vi = VideoInfo(video_id=video_id, title=title)
                vi.local_path = local_path
                await repo3.save_video(vi, record.task_id if record else "", request.state.user_id)
                await repo3.close()
            except Exception as e:
                logger.warning("Failed to save download record: %s", e)

        if not Path(local_path).exists():
            raise HTTPException(status_code=400, detail="视频文件不存在")

        # ── Run analysis ─────────────────────────────────────────────
        from douyin_downloader.video_analyzer import analyze_video_async
        analysis_result = await analyze_video_async(
            local_path, ocr_enabled=True, asr_enabled=True,
        )
        repo2 = AsyncVideoRepository()
        saved = await repo2.save_analysis(
            video_id=video_id,
            user_id=request.state.user_id,
            task_id=record.task_id if record else None,
            video_path=local_path,
            ocr_text=analysis_result.ocr_text,
            asr_text=analysis_result.asr_text,
            ocr_error=analysis_result.ocr_error,
            asr_error=analysis_result.asr_error,
        )
        await repo2.close()
        return saved.to_dict()
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Analysis failed for %s: %s", video_id, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"分析失败: {e}")
    finally:
        if repo._session:
            await repo.close()


@app.get("/api/videos/{video_id}/analysis")
async def get_video_analysis(video_id: str, request: Request):
    """Get content analysis for a specific video."""
    from douyin_downloader.database_async import AsyncVideoRepository
    repo = AsyncVideoRepository()
    try:
        analysis = await repo.get_analysis(video_id, request.state.user_id)
        if not analysis:
            raise HTTPException(status_code=404, detail="Analysis not found")
        return analysis.to_dict()
    finally:
        await repo.close()


@app.get("/api/analysis/search")
async def search_analysis(q: str = Query(..., min_length=1, description="Search keyword"), request: Request = None):
    """Search video content (OCR + ASR text) for a keyword."""
    from douyin_downloader.database_async import AsyncVideoRepository
    repo = AsyncVideoRepository()
    user_id = request.state.user_id if request else ""
    try:
        results = await repo.search_text_by_user(user_id, q, limit=50)
        return {
            "query": q,
            "count": len(results),
            "results": [r.to_dict() for r in results],
        }
    finally:
        await repo.close()


# ── Proxy management ───────────────────────────────────────────────────────

@app.get("/api/proxy/stats")
async def proxy_stats():
    """Get proxy pool statistics."""
    try:
        session = await task_manager._get_session()
        if session._proxy_manager:
            return session._proxy_manager.get_stats()
        return {"total": 0, "available": 0, "entries": [], "note": "No proxy configured"}
    except Exception as e:
        return {"error": str(e)}


@app.post("/api/proxy/rotate")
async def proxy_rotate():
    """Force proxy rotation."""
    try:
        session = await task_manager._get_session()
        ok = await session.rotate_proxy()
        return {"rotated": ok, "message": "Proxy rotated" if ok else "No proxy available"}
    except Exception as e:
        return {"rotated": False, "error": str(e)}


# ── Health check ────────────────────────────────────────────────────────────

@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "ws_connections": ws_manager.active_connections,
        "active_tasks": sum(
            1 for t in task_manager._tasks.values()
            if t.status in ("running", "extracting", "downloading")
        ),
    }


# ── Startup / Shutdown ──────────────────────────────────────────────────────

@app.on_event("startup")
async def startup():
    """Initialize async DB, start cleanup task, and pre-warm browser session."""
    from douyin_downloader.database_async import ensure_async_db
    logger.info("Initializing async database...")
    await ensure_async_db()

    # Start periodic cleanup of old downloads (30 days)
    asyncio.create_task(_cleanup_old_downloads())

    # ── Auto-fetch proxies if proxy_file is configured ──────────────
    proxy_file = config.anti_block.proxy_file
    if proxy_file:
        from pathlib import Path
        pf = Path(proxy_file)
        # Fetch if file doesn't exist or is older than 30 minutes
        need_fetch = (
            not pf.exists()
            or (pf.stat().st_mtime < __import__('time').time() - 1800)
        )
        if need_fetch:
            logger.info("Fetching fresh proxy list...")
            try:
                from douyin_downloader.anti_block.proxy_sources import write_proxy_file
                count = await write_proxy_file(
                    str(pf), max_proxies=30, verify=True,
                )
                logger.info("Proxy list refreshed: %d proxies", count)
            except Exception as e:
                logger.warning("Proxy fetch failed (will use existing/cached): %s", e)
        else:
            logger.info("Using cached proxy file: %s", proxy_file)

        # Start periodic proxy refresh (every 30 minutes)
        asyncio.create_task(_refresh_proxies_periodically())

    logger.info("Pre-warming browser session...")
    try:
        await task_manager._get_session()
        logger.info("Browser session ready.")
    except Exception as e:
        logger.warning(f"Pre-warm failed (will retry on first use): {e}")


async def _refresh_proxies_periodically():
    """Refresh proxy list every 30 minutes."""
    while True:
        await asyncio.sleep(1800)  # 30 minutes
        try:
            from douyin_downloader.anti_block.proxy_sources import write_proxy_file
            proxy_file = config.anti_block.proxy_file
            if proxy_file:
                count = await write_proxy_file(
                    str(proxy_file), max_proxies=30, verify=True,
                )
                logger.info("Proxy list auto-refreshed: %d proxies", count)
                # Reload proxy manager
                try:
                    session = await task_manager._get_session()
                    session._proxy_manager = ProxyManager.from_file(
                        str(proxy_file),
                        strategy=config.anti_block.proxy_strategy,
                        cooldown_seconds=config.anti_block.proxy_cooldown,
                    )
                    logger.info("Proxy manager reloaded")
                except Exception as e:
                    logger.warning("Failed to reload proxy manager: %s", e)
        except Exception as e:
            logger.warning("Periodic proxy refresh failed: %s", e)


async def _cleanup_old_downloads():
    """Periodically delete video files older than 30 days, mark in DB."""
    while True:
        await asyncio.sleep(3600)  # Check every hour
        try:
            from douyin_downloader.database_async import AsyncVideoRepository
            from datetime import timedelta
            cutoff = datetime.now(timezone.utc) - timedelta(days=30)
            repo = AsyncVideoRepository()
            await repo._ensure_session()
            from sqlalchemy import select, update
            from douyin_downloader.database import VideoRecord
            stmt = select(VideoRecord).filter(
                VideoRecord.local_path != "",
                VideoRecord.created_at < cutoff,
            )
            result = await repo._session.execute(stmt)
            old = result.scalars().all()
            for v in old:
                path = Path(v.local_path)
                if path.exists():
                    path.unlink()
                    logger.info("Cleaned up old download: %s", path)
                # Clear paths in DB but keep record
                await repo._session.execute(
                    update(VideoRecord)
                    .where(VideoRecord.id == v.id)
                    .values(local_path="")
                )
            if old:
                await repo._session.commit()
                logger.info("Cleaned up %d old downloads (> 30 days)", len(old))
            await repo.close()
        except Exception as e:
            logger.warning("Cleanup task error: %s", e)


@app.on_event("shutdown")
async def shutdown():
    await task_manager.shutdown()


# ── Main ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn

    logger.info("Starting Douyin Downloader Web Server...")
    logger.info("Open http://localhost:8000 in your browser")

    port = int(os.getenv("PORT", "9000"))
    uvicorn.run(
        "web.app:app",
        host="0.0.0.0",
        port=port,
        reload=False,
        log_level="info",
    )
