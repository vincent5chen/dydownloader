"""
Tests for base extractor parsing logic (extractors/base.py).

Tests the static parsing methods that convert API JSON to VideoInfo objects.
Does NOT require Playwright — pure unit tests on data parsing.
"""

from douyin_downloader.extractors.base import API_PATTERNS, BaseExtractor
from douyin_downloader.models import AuthorInfo, VideoInfo


class TestParseAuthor:
    """Author parsing from API response data."""

    def test_full_author(self):
        data = {
            "uid": "123456",
            "nickname": "测试作者",
            "signature": "个人简介",
            "avatar_thumb": {
                "url_list": ["https://example.com/avatar.jpg"],
            },
            "stats": {
                "follower_count": 50000,
                "following_count": 100,
                "total_favorited": 2000,
                "video_count": 150,
            },
        }
        author = BaseExtractor._parse_author(data)
        assert author.user_id == "123456"
        assert author.nickname == "测试作者"
        assert author.signature == "个人简介"
        assert author.avatar_url == "https://example.com/avatar.jpg"
        assert author.follower_count == 50000
        assert author.following_count == 100
        assert author.total_favorited == 2000
        assert author.video_count == 150

    def test_empty_author(self):
        author = BaseExtractor._parse_author({})
        assert author.user_id == ""
        assert author.nickname == ""

    def test_none_author(self):
        author = BaseExtractor._parse_author(None)
        assert author.user_id == ""

    def test_author_no_avatar(self):
        data = {"uid": "123", "nickname": "test"}
        author = BaseExtractor._parse_author(data)
        assert author.avatar_url == ""

    def test_author_with_avatar_168(self):
        """Fallback to avatar_168x168 when avatar_thumb missing."""
        data = {
            "uid": "123",
            "nickname": "test",
            "avatar_168x168": {
                "url_list": ["https://example.com/avatar_168.jpg"],
            },
        }
        author = BaseExtractor._parse_author(data)
        assert author.avatar_url == "https://example.com/avatar_168.jpg"

    def test_author_empty_stats(self):
        data = {
            "uid": "123",
            "nickname": "test",
            "stats": None,
        }
        author = BaseExtractor._parse_author(data)
        assert author.follower_count == 0


class TestParseVideo:
    """Video parsing from aweme dict."""

    def test_full_aweme(self, sample_aweme):
        video = BaseExtractor._parse_video(sample_aweme)
        assert isinstance(video, VideoInfo)
        assert video.video_id == "7433177272075078975"
        assert video.title == "测试视频标题 #搞笑 #日常"
        assert video.like_count == 12345
        assert video.comment_count == 678
        assert video.share_count == 234
        assert video.collect_count == 890
        assert video.view_count == 500000
        assert video.duration_ms == 15000
        assert video.cover_url == "https://example.com/cover.jpg"
        assert video.author is not None
        assert video.author.nickname == "测试作者"
        assert video.author.follower_count == 100000
        assert video.music_title == "测试背景音乐"
        assert video.create_time == 1735689600

    def test_download_url_uses_highest_bitrate(self, sample_aweme):
        video = BaseExtractor._parse_video(sample_aweme)
        # Should pick the 2Mbps URL (higher bitrate) from bit_rate list
        assert "video_high.mp4" in video.download_url

    def test_url_construction(self, sample_aweme):
        video = BaseExtractor._parse_video(sample_aweme)
        assert "douyin.com/video/7433177272075078975" in video.url

    def test_tags_extraction(self, sample_aweme):
        video = BaseExtractor._parse_video(sample_aweme)
        assert "搞笑" in video.tags
        assert "日常" in video.tags

    def test_cha_list_tags(self):
        """Tags from cha_list (challenge/topic list)."""
        aweme = {
            "aweme_id": "123",
            "desc": "test",
            "statistics": {},
            "author": {},
            "video": {},
            "cha_list": [
                {"cha_name": "挑战1"},
                {"cha_name": "挑战2"},
            ],
        }
        video = BaseExtractor._parse_video(aweme)
        assert "挑战1" in video.tags
        assert "挑战2" in video.tags

    def test_minimal_aweme(self):
        """Parsing should not crash on minimal data."""
        aweme = {
            "aweme_id": "123",
            "statistics": {},
            "author": {},
            "video": {},
        }
        video = BaseExtractor._parse_video(aweme)
        assert video.video_id == "123"
        assert video.title == ""
        assert video.like_count == 0

    def test_statistics_camel_case(self):
        """Some API versions use camelCase stat keys."""
        aweme = {
            "aweme_id": "123",
            "desc": "test",
            "statistics": {
                "diggCount": 100,
                "commentCount": 20,
                "shareCount": 10,
                "collectCount": 5,
                "playCount": 1000,
            },
            "author": {},
            "video": {},
        }
        video = BaseExtractor._parse_video(aweme)
        assert video.like_count == 100
        assert video.comment_count == 20
        assert video.share_count == 10
        assert video.collect_count == 5
        assert video.view_count == 1000


class TestGetBestVideoUrl:
    """Best video URL selection logic."""

    def test_bitrate_priority(self):
        """bit_rate list should be preferred, sorted by bitrate."""
        video_data = {
            "bit_rate": [
                {
                    "bit_rate": 500000,
                    "play_addr": {
                        "url_list": ["https://example.com/low.mp4"],
                    },
                },
                {
                    "bit_rate": 3000000,
                    "play_addr": {
                        "url_list": ["https://example.com/high.mp4"],
                    },
                },
            ],
            "download_addr": {
                "url_list": ["https://example.com/download.mp4"],
            },
        }
        url = BaseExtractor._get_best_video_url(video_data)
        assert "high.mp4" in url

    def test_fallback_to_download_addr(self):
        """Without bit_rate, fall back to download_addr."""
        video_data = {
            "download_addr": {
                "url_list": ["https://example.com/download.mp4"],
            },
        }
        url = BaseExtractor._get_best_video_url(video_data)
        assert "download.mp4" in url

    def test_fallback_to_play_addr(self):
        """Without bit_rate or download_addr, try play_addr."""
        video_data = {
            "play_addr": {
                "url_list": ["https://example.com/play.mp4"],
            },
        }
        url = BaseExtractor._get_best_video_url(video_data)
        assert "play.mp4" in url

    def test_fallback_to_h264(self):
        """Last fallback: play_addr_h264."""
        video_data = {
            "play_addr_h264": {
                "url_list": ["https://example.com/h264.mp4"],
            },
        }
        url = BaseExtractor._get_best_video_url(video_data)
        assert "h264.mp4" in url

    def test_empty_video_data(self):
        url = BaseExtractor._get_best_video_url({})
        assert url == ""

    def test_none_video_data(self):
        url = BaseExtractor._get_best_video_url(None)
        assert url == ""


class TestStripWatermark:
    """Watermark stripping from CDN URLs."""

    def test_strip_playwm(self):
        url = "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=xxx"
        result = BaseExtractor._strip_watermark(url)
        assert "playwm" not in result
        assert "play/" in result or "play?" in result

    def test_strip_noop(self):
        """URL without watermark should be unchanged."""
        url = "https://example.com/video.mp4"
        result = BaseExtractor._strip_watermark(url)
        assert result == url

    def test_strip_empty(self):
        result = BaseExtractor._strip_watermark("")
        assert result == ""


class TestApiPatterns:
    """API pattern constants."""

    def test_all_patterns_defined(self):
        assert API_PATTERNS["video_detail"] is not None
        assert API_PATTERNS["user_posts"] is not None
        assert API_PATTERNS["search_items"] is not None
        assert API_PATTERNS["user_profile"] is not None
        assert API_PATTERNS["topic_feed"] is not None
        assert API_PATTERNS["music_feed"] is not None
        assert API_PATTERNS["general_search"] is not None
        assert API_PATTERNS["related_feed"] is not None

    def test_patterns_are_strings(self):
        for key, pattern in API_PATTERNS.items():
            assert isinstance(pattern, str), f"{key} should be a string"
            assert len(pattern) > 0, f"{key} should not be empty"
