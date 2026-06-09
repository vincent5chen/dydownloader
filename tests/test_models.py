"""
Tests for data models (models.py).
"""

from douyin_downloader.models import (
    AuthorInfo,
    PageType,
    ParsedURL,
    VideoInfo,
)


class TestPageType:
    """PageType enum."""

    def test_all_types_exist(self):
        assert PageType.SHORT_LINK is not None
        assert PageType.SINGLE_VIDEO is not None
        assert PageType.USER_PROFILE is not None
        assert PageType.SEARCH is not None
        assert PageType.TOPIC is not None
        assert PageType.MUSIC is not None

    def test_types_are_unique(self):
        values = [
            PageType.SHORT_LINK,
            PageType.SINGLE_VIDEO,
            PageType.USER_PROFILE,
            PageType.SEARCH,
            PageType.TOPIC,
            PageType.MUSIC,
        ]
        assert len(values) == len(set(values))


class TestParsedURL:
    """ParsedURL dataclass."""

    def test_create_minimal(self):
        p = ParsedURL(PageType.SINGLE_VIDEO, "123", "https://example.com")
        assert p.page_type == PageType.SINGLE_VIDEO
        assert p.identifier == "123"
        assert p.original_url == "https://example.com"
        assert p.resolved_url is None

    def test_create_with_resolved(self):
        p = ParsedURL(
            PageType.SHORT_LINK,
            "abc",
            "https://v.douyin.com/abc/",
            resolved_url="https://www.douyin.com/video/123",
        )
        assert p.resolved_url == "https://www.douyin.com/video/123"


class TestAuthorInfo:
    """AuthorInfo dataclass."""

    def test_defaults(self):
        a = AuthorInfo()
        assert a.user_id == ""
        assert a.nickname == ""
        assert a.follower_count == 0

    def test_full_creation(self):
        a = AuthorInfo(
            user_id="123",
            nickname="测试作者",
            signature="简介",
            avatar_url="https://example.com/avatar.jpg",
            follower_count=10000,
            following_count=100,
            total_favorited=500,
            video_count=50,
        )
        assert a.user_id == "123"
        assert a.follower_count == 10000


class TestVideoInfo:
    """VideoInfo dataclass."""

    def test_defaults(self):
        v = VideoInfo()
        assert v.video_id == ""
        assert v.title == ""
        assert v.tags == []
        assert v.like_count == 0
        assert v.download_url == ""
        assert v.author is None

    def test_duration_seconds(self):
        v = VideoInfo(duration_ms=65000)
        assert v.duration_seconds == 65.0

    def test_duration_seconds_zero(self):
        v = VideoInfo(duration_ms=0)
        assert v.duration_seconds == 0.0

    def test_formatted_duration_minutes(self):
        v = VideoInfo(duration_ms=125000)  # 2:05
        assert v.formatted_duration == "2:05"

    def test_formatted_duration_seconds_only(self):
        v = VideoInfo(duration_ms=45000)  # 0:45
        assert v.formatted_duration == "0:45"

    def test_formatted_duration_zero(self):
        v = VideoInfo(duration_ms=0)
        assert v.formatted_duration == "0:00"

    def test_formatted_duration_long(self):
        v = VideoInfo(duration_ms=3661000)  # 61:01
        assert v.formatted_duration == "61:01"

    def test_full_creation(self, sample_video_info):
        v = sample_video_info
        assert v.video_id == "7433177272075078975"
        assert v.title == "测试视频"
        assert len(v.tags) == 2
        assert v.author.nickname == "测试作者"

    def test_local_path_default(self):
        v = VideoInfo()
        assert v.local_path is None

    def test_tags_default_empty(self):
        v = VideoInfo()
        assert isinstance(v.tags, list)
        assert len(v.tags) == 0
