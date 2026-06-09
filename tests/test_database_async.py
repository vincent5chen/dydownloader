"""
Tests for AsyncVideoRepository using SQLite in-memory (aiosqlite).

Tests CRUD operations, deadlock retry, and upsert logic.
"""

import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio

# Override DB config to use SQLite for testing
os.environ.pop("DATABASE_URL", None)
os.environ["DB_ENGINE"] = "sqlite"

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from douyin_downloader.database import (
    Base, TaskRecord, UserRecord, VideoRecord, TaskPage,
)
from douyin_downloader.models import AuthorInfo, VideoInfo
from douyin_downloader.auth import generate_user_id


# ── In-memory SQLite engine for testing ───────────────────────────────────

@pytest_asyncio.fixture
async def repo():
    """Create an AsyncVideoRepository with in-memory SQLite."""
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Patch the module-level engine/session
    import douyin_downloader.database_async as da
    original_engine = da._async_engine
    original_factory = da._async_session_factory

    da._async_engine = engine
    da._async_session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    r = da.AsyncVideoRepository()
    yield r
    await r.close()

    # Restore
    da._async_engine = original_engine
    da._async_session_factory = original_factory
    await engine.dispose()


# ── Helper ─────────────────────────────────────────────────────────────────

def make_video_info(video_id: str, title: str = "测试", author_id: str = "douyin_author_1",
                    author_name: str = "测试作者", download_url: str = "",
                    like_count: int = 100, collect_count: int = 3) -> VideoInfo:
    return VideoInfo(
        video_id=video_id,
        title=title,
        url=f"https://www.douyin.com/video/{video_id}",
        tags=["测试", "标签"],
        like_count=like_count,
        comment_count=10,
        share_count=5,
        collect_count=collect_count,
        view_count=1000,
        duration_ms=15000,
        cover_url="https://example.com/cover.jpg",
        download_url=download_url,
        author=AuthorInfo(user_id=author_id, nickname=author_name, follower_count=500),
        music_title="背景音乐",
        create_time=1735689600,
    )


# ── Tests ──────────────────────────────────────────────────────────────────

class TestUserOps:
    """User CRUD operations."""

    @pytest.mark.asyncio
    async def test_create_anonymous_user(self, repo):
        uid = generate_user_id()
        user = await repo.create_user(uid, "anonymous")
        assert user.user_id == uid
        assert user.type == "anonymous"
        assert user.email is None
        assert user.password_hash is None

    @pytest.mark.asyncio
    async def test_create_registered_user(self, repo):
        uid = generate_user_id()
        user = await repo.create_user(uid, "registered", email="test@example.com",
                                      password_hash="$2b$hashed")
        assert user.type == "registered"
        assert user.email == "test@example.com"

    @pytest.mark.asyncio
    async def test_get_user(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        user = await repo.get_user(uid)
        assert user is not None
        assert user.user_id == uid

    @pytest.mark.asyncio
    async def test_get_nonexistent_user(self, repo):
        user = await repo.get_user("nonexistent")
        assert user is None

    @pytest.mark.asyncio
    async def test_get_user_by_email(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid, "registered", email="findme@test.com")
        user = await repo.get_user_by_email("findme@test.com")
        assert user is not None
        assert user.user_id == uid

    @pytest.mark.asyncio
    async def test_upgrade_user(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid, "anonymous")
        from douyin_downloader.auth import hash_password
        hashed = hash_password("mypassword")
        user = await repo.upgrade_user(uid, "upgraded@test.com", hashed)
        assert user is not None
        assert user.type == "registered"
        assert user.email == "upgraded@test.com"


class TestTaskOps:
    """Task CRUD operations."""

    @pytest.mark.asyncio
    async def test_create_task(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        task = await repo.create_task("task-1", uid, "https://douyin.com/user/xxx",
                                      page_type="USER_PROFILE")
        assert task.task_id == "task-1"

    @pytest.mark.asyncio
    async def test_update_task_status(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("task-2", uid, "https://douyin.com/video/123")
        await repo.update_task_status("task-2", uid, "completed", videos_found=10)
        task = await repo.get_task("task-2", uid)
        assert task.status == "completed"
        assert task.videos_found == 10

    @pytest.mark.asyncio
    async def test_get_task_wrong_user(self, repo):
        uid1 = generate_user_id()
        uid2 = generate_user_id()
        await repo.create_user(uid1)
        await repo.create_user(uid2)
        await repo.create_task("task-3", uid1, "url")
        task = await repo.get_task("task-3", uid2)
        assert task is None  # Wrong user can't see task

    @pytest.mark.asyncio
    async def test_get_recent_tasks_by_user(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("task-a", uid, "url1")
        await repo.create_task("task-b", uid, "url2")
        tasks = await repo.get_recent_tasks_by_user(uid, limit=10)
        assert len(tasks) >= 2


class TestVideoOps:
    """Video CRUD and upsert."""

    @pytest.mark.asyncio
    async def test_save_video(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("vt-1", uid, "url")
        vi = make_video_info("video-123")
        record = await repo.save_video(vi, "vt-1", uid)
        assert record.video_id == "video-123"
        assert record.user_id == uid

    @pytest.mark.asyncio
    async def test_get_videos_by_task(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("vt-2", uid, "url")
        await repo.save_video(make_video_info("v1"), "vt-2", uid)
        await repo.save_video(make_video_info("v2"), "vt-2", uid)
        videos = await repo.get_videos_by_task("vt-2", uid)
        assert len(videos) == 2

    @pytest.mark.asyncio
    async def test_update_local_path(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("vt-3", uid, "url")
        await repo.save_video(make_video_info("v3"), "vt-3", uid)
        await repo.update_local_path("v3", uid, "/downloads/v3.mp4")
        videos = await repo.get_videos_by_task("vt-3", uid)
        assert videos[0].local_path == "/downloads/v3.mp4"

    @pytest.mark.asyncio
    async def test_search_videos_by_user(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("vt-4", uid, "url")
        await repo.save_video(make_video_info("v-search", "猫咪视频"), "vt-4", uid)
        await repo.save_video(make_video_info("v-other", "狗狗视频"), "vt-4", uid)
        results = await repo.search_videos_by_user(uid, "猫咪")
        assert len(results) == 1
        assert results[0].video_id == "v-search"

    @pytest.mark.asyncio
    async def test_get_cached_videos_by_author(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("vt-5", uid, "url")
        await repo.save_video(make_video_info("av1", author_id="douyin_author_1",
                                              author_name="测试作者"), "vt-5", uid)
        await repo.save_video(make_video_info("av2", author_id="douyin_author_2",
                                              author_name="其他作者"), "vt-5", uid)
        cached = await repo.get_cached_videos_by_author("douyin_author_1", uid)
        assert len(cached) == 1
        assert cached[0].video_id == "av1"

    @pytest.mark.asyncio
    async def test_cached_video_id_set(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("vt-6", uid, "url")
        await repo.save_video(make_video_info("cv1", author_id="douyin_a1"), "vt-6", uid)
        await repo.save_video(make_video_info("cv2", author_id="douyin_a1"), "vt-6", uid)
        ids = await repo.get_cached_video_id_set("douyin_a1", uid)
        assert ids == {"cv1", "cv2"}

    @pytest.mark.asyncio
    async def test_upsert_video_update_existing(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("vt-7", uid, "url")
        # Insert
        vi = make_video_info("up-vid", title="原标题", like_count=10, download_url="http://old.url")
        await repo.upsert_video_from_douyin(vi, uid, "vt-7")
        # Update
        vi2 = make_video_info("up-vid", title="新标题", like_count=200, download_url="http://new.url")
        await repo.upsert_video_from_douyin(vi2, uid, "vt-7")
        videos = await repo.get_videos_by_task("vt-7", uid)
        assert len(videos) == 1
        assert videos[0].title == "新标题"
        assert videos[0].like_count == 200
        assert videos[0].download_url == "http://new.url"

    @pytest.mark.asyncio
    async def test_upsert_video_preserves_local_path(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("vt-8", uid, "url")
        vi = make_video_info("lp-vid")
        await repo.upsert_video_from_douyin(vi, uid, "vt-8")
        await repo.update_local_path("lp-vid", uid, "/downloads/keep.mp4")
        # Upsert again
        vi2 = make_video_info("lp-vid", title="更新标题")
        await repo.upsert_video_from_douyin(vi2, uid, "vt-8")
        videos = await repo.get_videos_by_task("vt-8", uid)
        assert videos[0].local_path == "/downloads/keep.mp4"  # Preserved!
        assert videos[0].title == "更新标题"

    @pytest.mark.asyncio
    async def test_video_isolation_by_user(self, repo):
        uid1 = generate_user_id()
        uid2 = generate_user_id()
        await repo.create_user(uid1)
        await repo.create_user(uid2)
        await repo.create_task("vt-9a", uid1, "url")
        await repo.create_task("vt-9b", uid2, "url")
        await repo.save_video(make_video_info("isolated"), "vt-9a", uid1)
        # User 2 shouldn't see user 1's video
        vids = await repo.get_videos_by_task("vt-9a", uid2)
        assert len(vids) == 0


class TestTaskPageOps:
    """Task page cache (pagination). Requires MySQL for ON DUPLICATE KEY UPDATE."""

    @pytest.mark.asyncio
    @pytest.mark.skip(reason="Requires MySQL — ON DUPLICATE KEY UPDATE not in SQLite")
    async def test_upsert_and_get(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("tp-1", uid, "url")
        await repo.upsert_task_page("tp-1", uid, 2, cursor=100, next_cursor=200,
                                    has_more=True, video_json='[{"id":"v1"}]')
        page = await repo.get_task_page("tp-1", uid, 2)
        assert page is not None
        assert page.page_num == 2
        assert page.has_more is True

    @pytest.mark.asyncio
    @pytest.mark.skip(reason="Requires MySQL — ON DUPLICATE KEY UPDATE not in SQLite")
    async def test_upsert_updates_existing(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("tp-2", uid, "url")
        await repo.upsert_task_page("tp-2", uid, 3, has_more=True, video_json='[]')
        await repo.upsert_task_page("tp-2", uid, 3, has_more=False, video_json='[{"id":"v2"}]')
        page = await repo.get_task_page("tp-2", uid, 3)
        assert page.has_more is False


class TestStatsByUser:
    """Statistics aggregation."""

    @pytest.mark.asyncio
    async def test_stats(self, repo):
        uid = generate_user_id()
        await repo.create_user(uid)
        await repo.create_task("st-1", uid, "url")
        await repo.save_video(make_video_info("s1", like_count=10, collect_count=5), "st-1", uid)
        await repo.save_video(make_video_info("s2", like_count=20, collect_count=15), "st-1", uid)
        stats = await repo.get_stats_by_user(uid)
        assert stats["total_videos"] == 2
        assert stats["total_likes"] == 30
        assert stats["total_collects"] == 20
        assert stats["total_downloaded"] == 0
