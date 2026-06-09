"""
Tests for URL parsing and classification (url_parser.py).
"""

import pytest

from douyin_downloader.models import PageType, ParsedURL
from douyin_downloader.url_parser import get_page_url, parse


class TestParseSingleVideo:
    """Single video URL parsing."""

    def test_standard_video_url(self):
        result = parse("https://www.douyin.com/video/7433177272075078975")
        assert result.page_type == PageType.SINGLE_VIDEO
        assert result.identifier == "7433177272075078975"

    def test_video_url_no_www(self):
        result = parse("https://douyin.com/video/7433177272075078975")
        assert result.page_type == PageType.SINGLE_VIDEO

    def test_video_url_with_query_params(self):
        result = parse(
            "https://www.douyin.com/video/7433177272075078975"
            "?previous_page=web_code_link"
        )
        assert result.page_type == PageType.SINGLE_VIDEO
        assert result.identifier == "7433177272075078975"

    def test_note_url(self):
        result = parse("https://www.douyin.com/note/1234567890123456789")
        assert result.page_type == PageType.SINGLE_VIDEO
        assert result.identifier == "1234567890123456789"

    def test_auto_add_https(self):
        result = parse("www.douyin.com/video/7433177272075078975")
        assert result.page_type == PageType.SINGLE_VIDEO
        assert "https://" in result.original_url


class TestParseShortLink:
    """Short link URL parsing."""

    def test_short_link(self):
        result = parse("https://v.douyin.com/abc123/")
        assert result.page_type == PageType.SHORT_LINK
        assert result.identifier == "abc123"

    def test_short_link_no_trailing_slash(self):
        result = parse("https://v.douyin.com/abc123")
        assert result.page_type == PageType.SHORT_LINK

    def test_short_link_no_https(self):
        result = parse("v.douyin.com/xyz789")
        assert result.page_type == PageType.SHORT_LINK
        assert result.identifier == "xyz789"


class TestParseUserProfile:
    """User profile URL parsing."""

    def test_user_profile_url(self):
        result = parse("https://www.douyin.com/user/MS4wLjABAAAAxxxxx")
        assert result.page_type == PageType.USER_PROFILE
        assert result.identifier == "MS4wLjABAAAAxxxxx"

    def test_user_profile_with_modal(self):
        result = parse(
            "https://www.douyin.com/user/MS4wLjABAAAAxxx?modal_id=123456"
        )
        assert result.page_type == PageType.USER_PROFILE

    def test_generic_ms4w_url(self):
        """URLs like douyin.com/MS4wLjAB... without /user/ prefix."""
        result = parse("https://www.douyin.com/MS4wLjABabcdefghijk")
        assert result.page_type == PageType.USER_PROFILE
        assert result.identifier == "MS4wLjABabcdefghijk"


class TestParseSearch:
    """Search URL parsing."""

    def test_search_url_chinese(self):
        result = parse("https://www.douyin.com/search/美食")
        assert result.page_type == PageType.SEARCH
        assert result.identifier == "美食"

    def test_search_url_english(self):
        result = parse("https://www.douyin.com/search/cooking")
        assert result.page_type == PageType.SEARCH
        assert result.identifier == "cooking"

    def test_search_url_encoded(self):
        result = parse(
            "https://www.douyin.com/search/%E7%BE%8E%E9%A3%9F"
        )
        assert result.page_type == PageType.SEARCH
        assert result.identifier == "美食"

    def test_search_url_with_query(self):
        result = parse(
            "https://www.douyin.com/search/美食?type=general"
        )
        assert result.page_type == PageType.SEARCH
        assert result.identifier == "美食"

    def test_search_trailing_question_mark(self):
        # "/search/?" — the ? is parsed as literal char in keyword since
        # urlparse strips empty query strings, so path becomes /search/
        # and the regex matches with keyword="?"
        result = parse("https://www.douyin.com/search/?")
        assert result.page_type == PageType.SEARCH


class TestParseTopic:
    """Topic URL parsing."""

    def test_topic_url(self):
        result = parse("https://www.douyin.com/topic/123456789")
        assert result.page_type == PageType.TOPIC
        assert result.identifier == "123456789"


class TestParseMusic:
    """Music URL parsing."""

    def test_music_url(self):
        result = parse("https://www.douyin.com/music/987654321")
        assert result.page_type == PageType.MUSIC
        assert result.identifier == "987654321"


class TestParseInvalid:
    """Invalid URL handling."""

    def test_non_douyin_url_raises(self):
        with pytest.raises(ValueError, match="Not a recognized Douyin URL"):
            parse("https://www.example.com/video/123")

    def test_unrecognized_douyin_url_raises(self):
        with pytest.raises(ValueError, match="Cannot classify"):
            parse("https://www.douyin.com/unknown/path")

    def test_whitespace_trimmed(self):
        result = parse("  https://www.douyin.com/video/123  ")
        assert result.identifier == "123"


class TestGetPageUrl:
    """Building page URLs from ParsedURL."""

    def test_get_video_page_url(self):
        parsed = ParsedURL(PageType.SINGLE_VIDEO, "123", "original")
        url = get_page_url(parsed)
        assert url == "https://www.douyin.com/video/123"

    def test_get_user_page_url(self):
        parsed = ParsedURL(
            PageType.USER_PROFILE, "MS4wLjABxxx", "original"
        )
        url = get_page_url(parsed)
        assert url == "https://www.douyin.com/user/MS4wLjABxxx"

    def test_get_search_page_url(self):
        parsed = ParsedURL(PageType.SEARCH, "美食", "original")
        url = get_page_url(parsed)
        assert "douyin.com/search/" in url

    def test_resolved_url_takes_priority(self):
        parsed = ParsedURL(
            PageType.SHORT_LINK, "abc", "https://v.douyin.com/abc/"
        )
        parsed.resolved_url = "https://www.douyin.com/video/123"
        url = get_page_url(parsed)
        assert url == "https://www.douyin.com/video/123"

    def test_short_link_raises(self):
        parsed = ParsedURL(PageType.SHORT_LINK, "abc", "original")
        with pytest.raises(ValueError, match="Cannot build URL"):
            get_page_url(parsed)
