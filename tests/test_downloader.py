"""
Tests for video downloader (downloader.py).
"""

from pathlib import Path

import pytest

from douyin_downloader.config import Settings
from douyin_downloader.downloader import VideoDownloader, sanitize_filename


class TestSanitizeFilename:
    """Filename sanitization tests."""

    def test_normal_filename(self):
        result = sanitize_filename("作者 - 视频标题")
        assert result == "作者 - 视频标题"

    def test_special_characters(self):
        result = sanitize_filename('文件<>:"/\\|?*名称')
        # All special chars replaced with _
        assert "文件" in result
        assert "名称" in result
        assert "<" not in result
        assert ">" not in result
        assert ":" not in result
        assert '"' not in result
        assert "/" not in result
        assert "\\" not in result
        assert "|" not in result
        assert "?" not in result
        assert "*" not in result

    def test_leading_trailing_whitespace(self):
        result = sanitize_filename("  标题  ")
        assert result == "标题"

    def test_leading_trailing_dots(self):
        result = sanitize_filename("...标题...")
        assert result == "标题"

    def test_collapsed_underscores(self):
        result = sanitize_filename("a___b")
        assert result == "a_b"

    def test_too_long(self):
        long_name = "x" * 250
        result = sanitize_filename(long_name, max_length=200)
        assert len(result) == 200
        assert result.endswith("...")

    def test_short_within_limit(self):
        short = "x" * 150
        result = sanitize_filename(short, max_length=200)
        assert len(result) == 150
        assert "..." not in result

    def test_empty_string(self):
        result = sanitize_filename("")
        assert result == "untitled"

    def test_only_special_chars(self):
        result = sanitize_filename('<>:"')
        assert len(result) > 0
        assert result != "untitled"  # should be underscores

    def test_english_filename(self):
        result = sanitize_filename("Hello World 2024")
        assert result == "Hello World 2024"


class TestBuildFilename:
    """Filename generation from VideoInfo."""

    def test_build_with_author_and_title(self, sample_video_info):
        config = Settings()
        config.download.file_name_template = "{author} - {title}"
        downloader = VideoDownloader(config)
        filename = downloader._build_filename(sample_video_info)
        assert filename.startswith("测试作者 - 测试视频")
        assert filename.endswith(".mp4")

    def test_build_with_id_template(self, sample_video_info):
        config = Settings()
        config.download.file_name_template = "{id}"
        downloader = VideoDownloader(config)
        filename = downloader._build_filename(sample_video_info)
        assert filename == "7433177272075078975.mp4"

    def test_build_no_author(self):
        from douyin_downloader.models import VideoInfo
        config = Settings()
        video = VideoInfo(video_id="123", title="测试", author=None)
        downloader = VideoDownloader(config)
        filename = downloader._build_filename(video)
        assert filename.startswith("unknown -")

    def test_build_no_title(self):
        from douyin_downloader.models import VideoInfo, AuthorInfo
        config = Settings()
        video = VideoInfo(
            video_id="123",
            title="",
            author=AuthorInfo(nickname="作者"),
        )
        downloader = VideoDownloader(config)
        filename = downloader._build_filename(video)
        assert "123" in filename  # falls back to video id in title position
