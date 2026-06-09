"""
MySQL database persistence for Douyin video metadata.

Stores video information and task records in MySQL using SQLAlchemy
(aiomysql async driver). Serves as the primary persistence layer,
replacing/supplementing the Excel export.

Database: douyin_downloader (created automatically on first use)
"""

import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    func,
    Index,
)
from sqlalchemy.orm import DeclarativeBase, Session, relationship, sessionmaker

from .models import VideoInfo

logger = logging.getLogger(__name__)


# ── Database URL construction ────────────────────────────────────────────

def _get_db_url() -> str:
    """Build MySQL connection URL from environment or defaults."""
    # Try DATABASE_URL first
    db_url = os.getenv("DATABASE_URL", "")
    if db_url:
        return db_url

    # Build from individual env vars
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "3306")
    user = os.getenv("DB_USER", "root")
    password = os.getenv("DB_PASSWORD", "")
    db_name = os.getenv("DB_NAME", "douyin_downloader")

    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{db_name}"


# ── Load .env from project root ──────────────────────────────────────────

def _load_dotenv():
    """Load .env file from project root if python-dotenv is available."""
    try:
        from dotenv import load_dotenv
        # Look for .env in project root (3 levels up from this file)
        project_root = Path(__file__).resolve().parent.parent.parent
        env_file = project_root / ".env"
        if env_file.exists():
            load_dotenv(env_file)
    except ImportError:
        pass


_load_dotenv()

DATABASE_URL = _get_db_url()


# ── SQLAlchemy engine & session ──────────────────────────────────────────

_engine = None
_SessionLocal = None


def get_engine():
    """Get or create the SQLAlchemy engine."""
    global _engine
    if _engine is None:
        _engine = create_engine(
            DATABASE_URL,
            pool_size=5,
            max_overflow=10,
            pool_recycle=3600,
            echo=False,
        )
    return _engine


def get_session() -> Session:
    """Get a new synchronous SQLAlchemy session."""
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine())
    return _SessionLocal()


# ── ORM Base ─────────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    pass


# ── Models ───────────────────────────────────────────────────────────────

class UserRecord(Base):
    """
    User account — supports anonymous (guest) and registered users.

    Anonymous users: type='anonymous', email=NULL, password_hash=NULL
    Registered users: type='registered', email set, password_hash set
    Registration upgrades an anonymous record in-place (same user_id).
    """
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), unique=True, nullable=False, index=True,
                     comment="Public user UUID")
    email = Column(String(255), nullable=True, unique=True,
                   comment="Email (NULL for anonymous)")
    password_hash = Column(String(255), nullable=True,
                           comment="bcrypt hash (NULL for anonymous)")
    type = Column(String(32), default="anonymous",
                  comment="anonymous | registered | premium")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))

    # Relationships
    tasks = relationship("TaskRecord", back_populates="user", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<UserRecord user_id={self.user_id} type={self.type}>"


class TaskRecord(Base):
    """
    Record of a download/extraction task.

    One task can produce many videos.
    """
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(32), unique=True, nullable=False, index=True)
    user_id = Column(String(64), ForeignKey("users.user_id"), nullable=False, index=True,
                     comment="Owner user ID")
    url = Column(String(2048), nullable=False, comment="Original Douyin URL")
    page_type = Column(String(32), default="", comment="SINGLE_VIDEO, USER_PROFILE, etc.")
    status = Column(String(32), default="pending", comment="pending/running/completed/failed")
    videos_found = Column(Integer, default=0)
    videos_downloaded = Column(Integer, default=0)
    videos_failed = Column(Integer, default=0)
    excel_path = Column(String(1024), default="")
    error = Column(Text, default="")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    finished_at = Column(DateTime, nullable=True)

    # Relationships
    user = relationship("UserRecord", back_populates="tasks")
    videos = relationship("VideoRecord", back_populates="task", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<TaskRecord task_id={self.task_id} status={self.status}>"


class VideoRecord(Base):
    """
    Record of a single downloaded/extracted Douyin video.

    Mirrors the VideoInfo dataclass fields plus task association.
    """
    __tablename__ = "videos"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(32), ForeignKey("tasks.task_id"), nullable=False, index=True)
    user_id = Column(String(64), ForeignKey("users.user_id"), nullable=False, index=True,
                     comment="Owner user ID")

    # Video identity
    video_id = Column(String(64), nullable=False, comment="Douyin video ID")
    title = Column(String(1024), default="", comment="Video title/description")
    url = Column(String(2048), default="", comment="Douyin video page URL")
    tags = Column(Text, default="", comment="Comma-separated hashtags")

    # Statistics
    like_count = Column(BigInteger, default=0, comment="点赞数")
    comment_count = Column(BigInteger, default=0, comment="评论数")
    share_count = Column(BigInteger, default=0, comment="分享数")
    collect_count = Column(BigInteger, default=0, comment="收藏数")
    view_count = Column(BigInteger, default=0, comment="播放量")

    # Media
    duration_ms = Column(Integer, default=0, comment="Duration in milliseconds")
    cover_url = Column(String(2048), default="")
    download_url = Column(String(2048), default="", comment="CDN download URL used")
    local_path = Column(String(1024), default="", comment="Local file path after download")

    # Author
    author_nickname = Column(String(256), default="")
    author_user_id = Column(String(64), default="")
    author_followers = Column(BigInteger, default=0)
    author_signature = Column(Text, default="")
    author_avatar_url = Column(String(2048), default="")

    # Music
    music_title = Column(String(512), default="")

    # Timestamps
    video_create_time = Column(DateTime, nullable=True, comment="Video publish time (UTC+8)")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # Relationship
    task = relationship("TaskRecord", back_populates="videos")

    # Indexes
    __table_args__ = (
        Index("idx_video_id", "video_id"),
        Index("idx_author_user_id", "author_user_id"),
        Index("idx_created_at", "created_at"),
        Index("idx_user_video", "user_id", "video_id", unique=True),
    )

    def __repr__(self):
        return f"<VideoRecord video_id={self.video_id} title={self.title[:30]}>"




class TaskPage(Base):
    __tablename__ = "task_pages"
    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(32), ForeignKey("tasks.task_id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String(64), ForeignKey("users.user_id"), nullable=False, index=True,
                     comment="Owner user ID")
    page_num = Column(Integer, nullable=False)
    cursor = Column(BigInteger, default=0)
    next_cursor = Column(BigInteger, default=0)
    has_more = Column(Boolean, default=False)
    video_json = Column(Text, default="")
    total_videos = Column(Integer, default=0)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (Index("idx_task_page", "task_id", "page_num", unique=True),)
    def __repr__(self):
        return f"<TaskPage task_id={self.task_id} page={self.page_num}>"

class VideoAnalysis(Base):
    """
    Content analysis results for a downloaded video.

    Stores OCR-extracted frame text and speech-to-text transcription.
    """
    __tablename__ = "video_analysis"

    id = Column(Integer, primary_key=True, autoincrement=True)
    video_id = Column(String(64), nullable=False, index=True, comment="Douyin video ID")
    task_id = Column(String(32), ForeignKey("tasks.task_id", ondelete="SET NULL"), nullable=True, index=True)
    user_id = Column(String(64), ForeignKey("users.user_id"), nullable=False, index=True,
                     comment="Owner user ID")
    video_path = Column(String(1024), default="", comment="Local video file path")
    ocr_text = Column(Text, default="", comment="OCR-extracted frame text")
    asr_text = Column(Text, default="", comment="Speech-to-text transcription")
    ocr_error = Column(String(512), default="")
    asr_error = Column(String(512), default="")
    has_content = Column(Boolean, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        has = "Y" if self.has_content else "N"
        return f"<VideoAnalysis video_id={self.video_id} content={has}>"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "video_id": self.video_id,
            "task_id": self.task_id,
            "video_path": self.video_path,
            "ocr_text": self.ocr_text,
            "asr_text": self.asr_text,
            "ocr_error": self.ocr_error,
            "asr_error": self.asr_error,
            "has_content": self.has_content,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


# ── Database initialization ──────────────────────────────────────────────

def init_db():
    """Create all tables if they don't exist."""
    engine = get_engine()
    Base.metadata.create_all(engine)
    logger.info("Database tables created/verified")


# ── CLI user helper ──────────────────────────────────────────────────────

CLI_USER_ID = "cli-default-user"

def get_or_create_cli_user(session) -> str:
    """Ensure CLI user exists, creating it if needed. Returns user_id."""
    user = session.query(UserRecord).filter_by(user_id=CLI_USER_ID).first()
    if not user:
        user = UserRecord(user_id=CLI_USER_ID, type="anonymous")
        session.add(user)
        session.commit()
    return CLI_USER_ID


# ── Repository functions ─────────────────────────────────────────────────

class VideoRepository:
    """
    CRUD operations for video records (sync — CLI use).

    All methods accept user_id. In CLI mode, defaults to CLI_USER_ID.
    """

    def __init__(self, user_id: str = ""):
        self._session: Optional[Session] = None
        self._user_id = user_id or CLI_USER_ID

    @property
    def session(self) -> Session:
        if self._session is None:
            self._session = get_session()
            # Ensure CLI user exists on first use
            get_or_create_cli_user(self._session)
        return self._session

    @property
    def user_id(self) -> str:
        return self._user_id

    def close(self):
        if self._session:
            self._session.close()
            self._session = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self._session:
            self._session.commit()
        self.close()

    # ── Task ───────────────────────────────────────────────────────────

    def create_task(
        self,
        task_id: str,
        url: str,
        page_type: str = "",
        status: str = "pending",
        user_id: str = "",
    ) -> TaskRecord:
        """Create a new task record."""
        record = TaskRecord(
            task_id=task_id,
            user_id=user_id or self._user_id,
            url=url,
            page_type=page_type,
            status=status,
        )
        self.session.add(record)
        self.session.commit()
        return record

    def update_task_status(
        self,
        task_id: str,
        status: str,
        videos_found: int = 0,
        videos_downloaded: int = 0,
        videos_failed: int = 0,
        excel_path: str = "",
        error: str = "",
        user_id: str = "",
    ):
        """Update task progress."""
        uid = user_id or self._user_id
        record = (
            self.session.query(TaskRecord)
            .filter_by(task_id=task_id, user_id=uid)
            .first()
        )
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
        self.session.commit()

    def get_task(self, task_id: str) -> Optional[TaskRecord]:
        """Get a task record by ID."""
        return self.session.query(TaskRecord).filter_by(task_id=task_id).first()

    def get_recent_tasks(self, limit: int = 20) -> list[TaskRecord]:
        """Get recent tasks, newest first."""
        return (
            self.session.query(TaskRecord)
            .order_by(TaskRecord.created_at.desc())
            .limit(limit)
            .all()
        )

    # ── Video ───────────────────────────────────────────────────────────

    def save_video(self, video: VideoInfo, task_id: str, user_id: str = "") -> VideoRecord:
        """
        Save a VideoInfo to the database.

        Args:
            video: VideoInfo dataclass from extraction.
            task_id: The task that produced this video.
            user_id: Owner user_id (defaults to CLI user).
        """
        uid = user_id or self._user_id

        # Convert create_time (unix timestamp) to datetime
        video_create_time = None
        if video.create_time:
            from datetime import timedelta
            video_create_time = datetime.fromtimestamp(
                video.create_time, tz=timezone.utc
            ) + timedelta(hours=8)  # UTC+8

        record = VideoRecord(
            task_id=task_id,
            user_id=uid,
            video_id=video.video_id,
            title=video.title or "",
            url=video.url or "",
            tags=", ".join(video.tags) if video.tags else "",
            like_count=video.like_count,
            comment_count=video.comment_count,
            share_count=video.share_count,
            collect_count=video.collect_count,
            view_count=video.view_count,
            duration_ms=video.duration_ms,
            cover_url=video.cover_url or "",
            download_url=video.download_url or "",
            local_path=str(video.local_path) if video.local_path else "",
            author_nickname=video.author.nickname if video.author else "",
            author_user_id=video.author.user_id if video.author else "",
            author_followers=video.author.follower_count if video.author else 0,
            author_signature=video.author.signature if video.author else "",
            author_avatar_url=video.author.avatar_url if video.author else "",
            music_title=video.music_title or "",
            video_create_time=video_create_time,
        )
        self.session.add(record)
        self.session.commit()
        logger.debug(f"Saved video {video.video_id} to database")
        return record

    def save_videos(self, videos: list[VideoInfo], task_id: str) -> list[VideoRecord]:
        """Save multiple videos in one transaction."""
        records = []
        for video in videos:
            record = self.save_video(video, task_id)
            records.append(record)
        return records

    def update_local_path(self, video_id: str, local_path: str, user_id: str = ""):
        """Update the local file path after download."""
        uid = user_id or self._user_id
        record = (
            self.session.query(VideoRecord)
            .filter_by(video_id=video_id, user_id=uid)
            .order_by(VideoRecord.created_at.desc())
            .first()
        )
        if record:
            record.local_path = local_path
            self.session.commit()

    def get_videos_by_task(self, task_id: str) -> list[VideoRecord]:
        """Get all videos for a task."""
        return (
            self.session.query(VideoRecord)
            .filter_by(task_id=task_id)
            .order_by(VideoRecord.id)
            .all()
        )

    def get_videos_by_author(self, author_user_id: str, limit: int = 50) -> list[VideoRecord]:
        """Get videos by author, newest first."""
        return (
            self.session.query(VideoRecord)
            .filter_by(author_user_id=author_user_id)
            .order_by(VideoRecord.video_create_time.desc())
            .limit(limit)
            .all()
        )

    def search_videos(self, keyword: str, limit: int = 50) -> list[VideoRecord]:
        """Search videos by title keyword."""
        return (
            self.session.query(VideoRecord)
            .filter(VideoRecord.title.contains(keyword))
            .order_by(VideoRecord.created_at.desc())
            .limit(limit)
            .all()
        )

    def get_stats(self) -> dict:
        """Get overall statistics."""
        total_videos = self.session.query(VideoRecord).count()
        total_tasks = self.session.query(TaskRecord).count()
        total_downloaded = (
            self.session.query(VideoRecord)
            .filter(VideoRecord.local_path != "")
            .count()
        )
        total_likes = self.session.query(
            func.sum(VideoRecord.like_count)
        ).scalar() or 0
        total_collects = self.session.query(
            func.sum(VideoRecord.collect_count)
        ).scalar() or 0

        return {
            "total_videos": total_videos,
            "total_tasks": total_tasks,
            "total_downloaded": total_downloaded,
            "total_likes": total_likes,
            "total_collects": total_collects,
        }

    # ── Analysis ────────────────────────────────────────────────────────

    def save_analysis(
        self,
        video_id: str,
        task_id: str,
        video_path: str,
        ocr_text: str = "",
        asr_text: str = "",
        ocr_error: str = "",
        asr_error: str = "",
        user_id: str = "",
    ) -> VideoAnalysis:
        """Save video content analysis results."""
        uid = user_id or self._user_id
        has_content = bool(ocr_text or asr_text)
        record = VideoAnalysis(
            video_id=video_id,
            user_id=uid,
            task_id=task_id,
            video_path=video_path,
            ocr_text=ocr_text,
            asr_text=asr_text,
            ocr_error=ocr_error,
            asr_error=asr_error,
            has_content=has_content,
        )
        self.session.add(record)
        self.session.commit()
        logger.debug(f"Saved analysis for video {video_id} (has_content={has_content})")
        return record

    def get_analysis(self, video_id: str, user_id: str = "") -> Optional[VideoAnalysis]:
        """Get analysis results for a specific video."""
        uid = user_id or self._user_id
        return (
            self.session.query(VideoAnalysis)
            .filter_by(video_id=video_id, user_id=uid)
            .order_by(VideoAnalysis.created_at.desc())
            .first()
        )

    def get_analyses_by_task(self, task_id: str, user_id: str = "") -> list[VideoAnalysis]:
        """Get all analyses for a task."""
        uid = user_id or self._user_id
        return (
            self.session.query(VideoAnalysis)
            .filter_by(task_id=task_id, user_id=uid)
            .order_by(VideoAnalysis.created_at.desc())
            .all()
        )

    def search_text(self, keyword: str, limit: int = 50, user_id: str = "") -> list[VideoAnalysis]:
        """Search OCR or ASR text for a keyword."""
        uid = user_id or self._user_id
        pattern = f"%{keyword}%"
        return (
            self.session.query(VideoAnalysis)
            .filter(
                VideoAnalysis.user_id == uid,
                (VideoAnalysis.ocr_text.like(pattern))
                | (VideoAnalysis.asr_text.like(pattern)),
            )
            .order_by(VideoAnalysis.created_at.desc())
            .limit(limit)
            .all()
        )


# ── Module-level convenience ─────────────────────────────────────────────

# Initialize tables on import (idempotent)
try:
    init_db()
except Exception as e:
    logger.warning(f"Database initialization deferred: {e}")
