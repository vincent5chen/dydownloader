"""
Tests for DouyinDirectAPI helpers (direct_api.py).

Tests cookie bridge, header construction, and API endpoint URL building.
Does NOT require Playwright or actual network calls.
"""

import pytest

from douyin_downloader.direct_api import (
    DEFAULT_HEADERS,
    DIRECT_API_ENDPOINTS,
    cookies_from_playwright_context,
    cookies_to_header,
    DouyinDirectAPI,
)


class TestCookieBridge:
    """Cookie conversion utilities."""

    def test_cookies_to_header(self):
        cookies = {"sessionid": "abc123", "s_v_web_id": "verify_xyz"}
        header = cookies_to_header(cookies)
        assert "sessionid=abc123" in header
        assert "s_v_web_id=verify_xyz" in header

    def test_cookies_to_header_empty(self):
        header = cookies_to_header({})
        assert header == ""

    def test_cookies_to_header_single(self):
        header = cookies_to_header({"key": "value"})
        assert header == "key=value"


class TestDirectApiEndpoints:
    """API endpoint URL construction."""

    def test_video_iteminfo_endpoint(self):
        url = DIRECT_API_ENDPOINTS["video_iteminfo"].format(video_id="123456")
        assert "iesdouyin.com" in url
        assert "iteminfo" in url
        assert "123456" in url

    def test_user_posts_endpoint(self):
        url = DIRECT_API_ENDPOINTS["user_posts"].format(
            post_type="post", sec_uid="MS4wxxx", count=18, max_cursor=0,
        )
        assert "iesdouyin.com" in url
        assert "aweme/post" in url
        assert "sec_uid=MS4wxxx" in url
        assert "count=18" in url
        assert "max_cursor=0" in url


class TestDefaultHeaders:
    """Default request headers."""

    def test_user_agent_set(self):
        assert "User-Agent" in DEFAULT_HEADERS
        assert len(DEFAULT_HEADERS["User-Agent"]) > 20

    def test_referer_is_douyin(self):
        assert "douyin.com" in DEFAULT_HEADERS["Referer"]

    def test_accept_json(self):
        assert "application/json" in DEFAULT_HEADERS["Accept"]


class TestDouyinDirectApiInit:
    """DouyinDirectAPI initialization."""

    def test_init_default(self):
        api = DouyinDirectAPI()
        assert api._cookies == {}
        assert api._session is None

    def test_init_with_cookies(self):
        api = DouyinDirectAPI(cookies={"sessionid": "test123"})
        assert api._cookies == {"sessionid": "test123"}

    def test_init_with_timeout(self):
        api = DouyinDirectAPI(timeout=60)
        assert api._timeout is not None
