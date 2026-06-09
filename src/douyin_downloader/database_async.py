"""
Async MySQL database persistence using sqlalchemy[asyncio] + aiomysql.

Multi-tenant: every record is bound to a user_id.
Provides SELECT ... FOR UPDATE, atomic upsert, and deadlock retry.

ORM models are shared with database.py — imported from there, not duplicated.
"""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

# Shared ORM models
from .database import (
    Base,
    TaskPage,
    TaskRecord,
    UserRecord,
    VideoAnalysis,
    VideoRecord,
)

from .models import VideoInfo

logger = logging.getLogger(__name__)


# ── Database URL construction ────────────────────────────────────────────

def _get_async_db_url() -> str:
    """Build async MySQL connection URL from environment or defaults."""
    db_url = os.getenv("DATABASE_URL", "")
    if db_url:
        if db_url.startswith("mysql+pymysql://"):
            db_url = db_url.replace("mysql+pymysql://", "mysql+aiomysql://")
        return db_url

    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "3306")
    user = os.getenv("DB_USER", "root")
    password = os.getenv("DB_PASSWORD", "")
    db_name = os.getenv("DB_NAME", "douyin_downloader")

    return f"mysql+aiomysql://{user}:{password}@{host}:{port}/{db_name}"


def _load_dotenv():
    """Load .env file from project root if python-dotenv is available."""
    try:
        from dotenv import load_dotenv
        project_root = Path(__file__).resolve().parent.parent.parent
        env_file = project_root / ".env"
        if env_file.exists():
            load_dotenv(env_file)
    except ImportError:
        pass


_load_dotenv()

ASYNC_DATABASE_URL = _get_async_db_url()

# ── Engine & session factory ─────────────────────────────────────────────

_async_engine = None
_async_session_factory = None


def get_async_engine():
    global _async_engine
    if _async_engine is None:
        _async_engine = create_async_engine(
            ASYNC_DATABASE_URL,
            pool_size=10,
            max_overflow=20,
            pool_recycle=3600,
            echo=False,
        )
    return _async_engine


def get_async_session_factory():
    global _async_session_factory
    if _async_session_factory is None:
        _async_session_factory = async_sessionmaker(
            bind=get_async_engine(),
            expire_on_commit=False,
        )
    return _async_session_factory


async def init_async_db():
    """Create all tables if they don't exist (async)."""
    engine = get_async_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Async database tables created/verified")


# ── Deadlock retry ───────────────────────────────────────────────────────

async def with_deadlock_retry(fn, max_retries: int = 3):
    """
    Execute an async DB operation with automatic deadlock retry.

    Args:
        fn: Async callable that performs the DB operation.
        max_retries: Maximum number of attempts (default 3).

    Returns:
        The return value of fn().

    Raises:
        OperationalError if all retries exhausted.
    """
    for attempt in range(1, max_retries + 1):
        try:
            return await fn()
        except OperationalError as e:
            msg = str(e)
            if ("Deadlock" in msg or "Lock wait timeout" in msg) \
                    and attempt < max_retries:
                delay = 0.1 * (2 ** (attempt - 1))
                logger.warning(
                    "Deadlock detected (attempt %d/%d), retrying in %.2fs...",
                    attempt, max_retries, delay,
                )
                await asyncio.sleep(delay)
                continue
            raise


# ── Async Repository ─────────────────────────────────────────────────────

class AsyncVideoRepository:
    """
    Async CRUD operations with multi-tenant user isolation.

    All data-access methods require a user_id parameter.
    Uses SELECT ... FOR UPDATE for stateful updates and
    INSERT ... ON DUPLICATE KEY UPDATE for atomic upserts.
    """

    def __init__(self):
        self._session: Optional[AsyncSession] = None

    async def _ensure_session(self):
        if self._session is None:
            factory = get_async_session_factory()
            self._session = factory()

    async def commit(self):
        if self._session:
            await self._session.commit()

    async def close(self):
        if self._session:
            await self._session.close()
            self._session = None

    async def __aenter__(self):
        await self._ensure_session()
        return self

    async def __aexit__(self, *args):
        if self._session and self._session.is_active:
            await self._session.commit()
        await self.close()

    # ── User ────────────────────────────────────────────────────────────

    async def get_user(self, user_id: str) -> Optional[UserRecord]:
        await self._ensure_session()
        stmt = select(UserRecord).filter_by(user_id=user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_user_by_email(self, email: str) -> Optional[UserRecord]:
        await self._ensure_session()
        stmt = select(UserRecord).filter_by(email=email)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_user(
        self, user_id: str, user_type: str = "anonymous",
        email: str | None = None, password_hash: str | None = None,
    ) -> UserRecord:
        await self._ensure_session()
        record = UserRecord(
            user_id=user_id,
            type=user_type,
            email=email,
            password_hash=password_hash,
        )
        self._session.add(record)
        await self._session.commit()
        return record

    async def upgrade_user(
        self, user_id: str, email: str, password_hash: str,
    ) -> Optional[UserRecord]:
        """Atomically upgrade anonymous→registered with FOR UPDATE lock."""
        await self._ensure_session()

        async def _do():
            stmt = (
                select(UserRecord)
                .filter_by(user_id=user_id)
                .with_for_update()
            )
            result = await self._session.execute(stmt)
            user = result.scalar_one_or_none()
            if not user:
                return None
            user.email = email
            user.password_hash = password_hash
            user.type = "registered"
            await self._session.commit()
            return user

        return await with_deadlock_retry(_do)

    # ── Task ────────────────────────────────────────────────────────────

    async def create_task(
        self,
        task_id: str,
        user_id: str,
        url: str,
        page_type: str = "",
        status: str = "pending",
    ) -> TaskRecord:
        await self._ensure_session()
        record = TaskRecord(
            task_id=task_id,
            user_id=user_id,
            url=url,
            page_type=page_type,
            status=status,
        )
        self._session.add(record)
        await self._session.commit()
        return record

    async def update_task_status(
        self,
        task_id: str,
        user_id: str,
        status: str,
        videos_found: int = 0,
        videos_downloaded: int = 0,
        videos_failed: int = 0,
        excel_path: str = "",
        error: str = "",
    ):
        """Update task with FOR UPDATE to prevent lost updates."""
        await self._ensure_session()

        async def _do():
            stmt = (
                select(TaskRecord)
                .filter_by(task_id=task_id, user_id=user_id)
                .with_for_update()
            )
            result = await self._session.execute(stmt)
            record = result.scalar_one_or_none()
            if not record:
                return
            record.status = status
            record.videos_found = videos_found
            record.videos_downloaded = videos_downloaded
            record.videos_failed = videos_failed
            if excel_path:
                record.excel_path = excel_path
            if error:
                record.error = error
            if status in ("completed", "failed"):
                record.finished_at = datetime.now(timezone.utc)
            await self._session.commit()

        await with_deadlock_retry(_do)

    async def get_task(self, task_id: str, user_id: str) -> Optional[TaskRecord]:
        await self._ensure_session()
        stmt = select(TaskRecord).filter_by(task_id=task_id, user_id=user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_recent_tasks(self, limit: int = 20) -> list[TaskRecord]:
        """Get all recent tasks (admin use — no user filter)."""
        await self._ensure_session()
        stmt = (
            select(TaskRecord)
            .order_by(TaskRecord.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_recent_tasks_by_user(
        self, user_id: str, limit: int = 50,
    ) -> list[TaskRecord]:
        """Get recent tasks for a specific user."""
        await self._ensure_session()
        stmt = (
            select(TaskRecord)
            .filter_by(user_id=user_id)
            .order_by(TaskRecord.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    # ── Video ────────────────────────────────────────────────────────────

    async def save_video(
        self, video: VideoInfo, task_id: str, user_id: str,
    ) -> VideoRecord:
        """
        Upsert video metadata by (user_id, video_id) unique key.
        Extraction saves all fields; download later updates only local_path.
        """
        await self._ensure_session()
        vid = video.video_id
        stmt = select(VideoRecord).filter_by(video_id=vid, user_id=user_id)
        result = await self._session.execute(stmt)
        existing = result.scalar_one_or_none()

        author_id = video.author.user_id if video.author else ""
        author_name = video.author.nickname if video.author else ""
        vct = None
        if video.create_time:
            vct = datetime.fromtimestamp(video.create_time, tz=timezone.utc) + timedelta(hours=8)

        if existing:
            existing.title = video.title or existing.title
            existing.cover_url = video.cover_url or existing.cover_url
            existing.tags = ", ".join(video.tags) if video.tags else existing.tags
            existing.like_count = video.like_count or existing.like_count
            existing.comment_count = video.comment_count or existing.comment_count
            existing.share_count = video.share_count or existing.share_count
            existing.collect_count = video.collect_count or existing.collect_count
            existing.view_count = video.view_count or existing.view_count
            existing.duration_ms = video.duration_ms or existing.duration_ms
            existing.download_url = video.download_url or existing.download_url
            if author_id: existing.author_user_id = author_id
            if author_name: existing.author_nickname = author_name
            existing.music_title = video.music_title or existing.music_title
            # Only overwrite local_path if video has one set
            lp = str(video.local_path) if video.local_path else ""
            if lp: existing.local_path = lp
            await self._session.commit()
            return existing

        record = VideoRecord(
            task_id=task_id, user_id=user_id,
            video_id=vid,
            title=video.title or "",
            url=video.url or f"https://www.douyin.com/video/{vid}",
            tags=", ".join(video.tags) if video.tags else "",
            like_count=video.like_count, comment_count=video.comment_count,
            share_count=video.share_count, collect_count=video.collect_count,
            view_count=video.view_count, duration_ms=video.duration_ms,
            cover_url=video.cover_url or "",
            download_url=video.download_url or "",
            local_path=str(video.local_path) if video.local_path else "",
            author_user_id=author_id, author_nickname=author_name,
            author_followers=video.author.follower_count if video.author else 0,
            author_signature=video.author.signature if video.author else "",
            author_avatar_url=video.author.avatar_url if video.author else "",
            music_title=video.music_title or "",
            video_create_time=vct,
        )
        self._session.add(record)
        await self._session.commit()
        logger.debug("Saved video %s for user %s", vid, user_id)
        return record

    async def mark_video_downloaded(
        self, video_id: str, user_id: str, local_path: str,
    ):
        """Update only the local_path for an already-saved video."""
        await self._ensure_session()
        stmt = (
            select(VideoRecord)
            .filter_by(video_id=video_id, user_id=user_id)
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        record = result.scalar_one_or_none()
        if record:
            record.local_path = local_path
            await self._session.commit()

    async def update_local_path(
        self, video_id: str, user_id: str, local_path: str,
    ):
        await self._ensure_session()

        async def _do():
            stmt = (
                select(VideoRecord)
                .filter_by(video_id=video_id, user_id=user_id)
                .order_by(VideoRecord.created_at.desc())
                .with_for_update()
            )
            result = await self._session.execute(stmt)
            record = result.scalars().first()
            if record:
                record.local_path = local_path
                await self._session.commit()

        await with_deadlock_retry(_do)

    async def get_videos_by_task(
        self, task_id: str, user_id: str,
    ) -> list[VideoRecord]:
        await self._ensure_session()
        stmt = (
            select(VideoRecord)
            .filter_by(task_id=task_id, user_id=user_id)
            .order_by(VideoRecord.id)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def search_videos_by_user(
        self, user_id: str, keyword: str, limit: int = 50,
    ) -> list[VideoRecord]:
        await self._ensure_session()
        stmt = (
            select(VideoRecord)
            .filter(
                VideoRecord.user_id == user_id,
                VideoRecord.title.contains(keyword),
            )
            .order_by(VideoRecord.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_stats_by_user(self, user_id: str) -> dict:
        await self._ensure_session()

        async def _count(model, *filters):
            stmt = select(func.count()).select_from(model)
            for f in filters:
                stmt = stmt.filter(f)
            return (await self._session.execute(stmt)).scalar() or 0

        async def _sum(col, *filters):
            stmt = select(func.sum(col))
            for f in filters:
                stmt = stmt.filter(f)
            return (await self._session.execute(stmt)).scalar() or 0

        uf = VideoRecord.user_id == user_id
        return {
            "total_videos": await _count(VideoRecord, uf),
            "total_tasks": await _count(TaskRecord, TaskRecord.user_id == user_id),
            "total_downloaded": await _count(VideoRecord, uf, VideoRecord.local_path != ""),
            "total_likes": await _sum(VideoRecord.like_count, uf),
            "total_collects": await _sum(VideoRecord.collect_count, uf),
        }

    # ── Cache: douyin author videos ──────────────────────────────────────

    async def get_cached_videos_by_author(
        self, author_user_id: str, user_id: str, limit: int = 500,
    ) -> list[VideoRecord]:
        """Get cached videos for a douyin author (scoped to service user)."""
        await self._ensure_session()
        stmt = (
            select(VideoRecord)
            .filter(
                VideoRecord.author_user_id == author_user_id,
                VideoRecord.user_id == user_id,
            )
            .order_by(VideoRecord.video_create_time.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_cached_video_id_set(
        self, author_user_id: str, user_id: str,
    ) -> set[str]:
        """Get set of cached video IDs for a douyin author."""
        await self._ensure_session()
        stmt = select(VideoRecord.video_id).filter(
            VideoRecord.author_user_id == author_user_id,
            VideoRecord.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        return {row[0] for row in result.all()}

    async def upsert_video_from_douyin(
        self, video_info, user_id: str, task_id: str,
    ) -> VideoRecord:
        """
        Insert or update a video from douyin extraction.
        Preserves local_path if already downloaded.
        """
        await self._ensure_session()
        vid = video_info.video_id

        stmt = (
            select(VideoRecord)
            .filter_by(video_id=vid, user_id=user_id)
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        existing = result.scalar_one_or_none()

        author_id = video_info.author.user_id if video_info.author else ""
        author_name = video_info.author.nickname if video_info.author else ""

        if existing:
            # Update douyin fields, preserve local_path and download status
            existing.title = video_info.title or existing.title
            existing.cover_url = video_info.cover_url or existing.cover_url
            existing.tags = ", ".join(video_info.tags) if video_info.tags else existing.tags
            existing.like_count = video_info.like_count
            existing.comment_count = video_info.comment_count
            existing.share_count = video_info.share_count
            existing.collect_count = video_info.collect_count
            existing.view_count = video_info.view_count
            existing.duration_ms = video_info.duration_ms or existing.duration_ms
            existing.download_url = video_info.download_url or existing.download_url
            existing.author_user_id = author_id or existing.author_user_id
            existing.author_nickname = author_name or existing.author_nickname
            existing.music_title = video_info.music_title or existing.music_title
            await self._session.commit()
            return existing
        else:
            vct = None
            if video_info.create_time:
                vct = datetime.fromtimestamp(video_info.create_time, tz=timezone.utc) + timedelta(hours=8)
            record = VideoRecord(
                user_id=user_id,
                task_id=task_id,
                video_id=vid,
                title=video_info.title or "",
                url=f"https://www.douyin.com/video/{vid}",
                tags=", ".join(video_info.tags) if video_info.tags else "",
                like_count=video_info.like_count,
                comment_count=video_info.comment_count,
                share_count=video_info.share_count,
                collect_count=video_info.collect_count,
                view_count=video_info.view_count,
                duration_ms=video_info.duration_ms,
                cover_url=video_info.cover_url or "",
                download_url=video_info.download_url or "",
                author_user_id=author_id,
                author_nickname=author_name,
                author_followers=video_info.author.follower_count if video_info.author else 0,
                music_title=video_info.music_title or "",
                video_create_time=vct,
            )
            self._session.add(record)
            await self._session.commit()
            return record

    # ── Task Page (pagination cache) ──────────────────────────────────────

    async def get_task_page(
        self, task_id: str, user_id: str, page_num: int,
    ) -> Optional[TaskPage]:
        await self._ensure_session()
        stmt = select(TaskPage).filter_by(
            task_id=task_id, user_id=user_id, page_num=page_num,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_task_page(
        self,
        task_id: str,
        user_id: str,
        page_num: int,
        cursor: int = 0,
        next_cursor: int = 0,
        has_more: bool = False,
        video_json: str = "",
        total_videos: int = 0,
    ):
        """
        Atomic upsert using INSERT ... ON DUPLICATE KEY UPDATE.
        Prevents race conditions when two concurrent page fetches
        try to insert the same page.
        """
        await self._ensure_session()

        async def _do():
            stmt = mysql_insert(TaskPage).values(
                task_id=task_id,
                user_id=user_id,
                page_num=page_num,
                cursor=cursor,
                next_cursor=next_cursor,
                has_more=has_more,
                video_json=video_json,
                total_videos=total_videos,
            )
            stmt = stmt.on_duplicate_key_update(
                video_json=stmt.inserted.video_json,
                next_cursor=stmt.inserted.next_cursor,
                has_more=stmt.inserted.has_more,
                total_videos=stmt.inserted.total_videos,
            )
            await self._session.execute(stmt)
            await self._session.commit()

        await with_deadlock_retry(_do)

    # ── Analysis ─────────────────────────────────────────────────────────

    async def save_analysis(
        self,
        video_id: str,
        user_id: str,
        task_id: str,
        video_path: str,
        ocr_text: str = "",
        asr_text: str = "",
        ocr_error: str = "",
        asr_error: str = "",
    ) -> VideoAnalysis:
        await self._ensure_session()
        has_content = bool(ocr_text or asr_text)
        record = VideoAnalysis(
            video_id=video_id,
            user_id=user_id,
            task_id=task_id,
            video_path=video_path,
            ocr_text=ocr_text,
            asr_text=asr_text,
            ocr_error=ocr_error,
            asr_error=asr_error,
            has_content=has_content,
        )
        self._session.add(record)
        await self._session.commit()
        logger.debug(
            "Saved analysis for video %s (has_content=%s)", video_id, has_content,
        )
        return record

    async def get_analysis(
        self, video_id: str, user_id: str,
    ) -> Optional[VideoAnalysis]:
        await self._ensure_session()
        stmt = (
            select(VideoAnalysis)
            .filter_by(video_id=video_id, user_id=user_id)
            .order_by(VideoAnalysis.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def get_analyses_by_task(
        self, task_id: str, user_id: str,
    ) -> list[VideoAnalysis]:
        await self._ensure_session()
        stmt = (
            select(VideoAnalysis)
            .filter_by(task_id=task_id, user_id=user_id)
            .order_by(VideoAnalysis.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def search_text_by_user(
        self, user_id: str, keyword: str, limit: int = 50,
    ) -> list[VideoAnalysis]:
        await self._ensure_session()
        pattern = f"%{keyword}%"
        stmt = (
            select(VideoAnalysis)
            .filter(
                VideoAnalysis.user_id == user_id,
                (VideoAnalysis.ocr_text.like(pattern))
                | (VideoAnalysis.asr_text.like(pattern)),
            )
            .order_by(VideoAnalysis.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())


# ── Module-level init ────────────────────────────────────────────────────

async def ensure_async_db():
    """Initialize async database tables (call on app startup)."""
    try:
        await init_async_db()
    except Exception as e:
        logger.warning("Async database initialization deferred: %s", e)
