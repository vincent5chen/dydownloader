"""
Shared pytest fixtures and configuration for douyin-downloader tests.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

# Ensure src/ is importable
_src_dir = Path(__file__).resolve().parent.parent / "src"
if str(_src_dir) not in sys.path:
    sys.path.insert(0, str(_src_dir))


@pytest.fixture
def temp_dir():
    """Create a temporary directory, cleaned up after test."""
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


@pytest.fixture
def sample_aweme():
    """A realistic sample aweme dict matching Douyin API response structure."""
    return {
        "aweme_id": "7433177272075078975",
        "desc": "测试视频标题 #搞笑 #日常",
        "create_time": 1735689600,
        "duration": 15000,
        "statistics": {
            "digg_count": 12345,
            "comment_count": 678,
            "share_count": 234,
            "collect_count": 890,
            "play_count": 500000,
        },
        "author": {
            "uid": "123456789",
            "nickname": "测试作者",
            "signature": "这是一个测试账号",
            "avatar_thumb": {
                "url_list": ["https://example.com/avatar.jpg"],
            },
            "stats": {
                "follower_count": 100000,
                "following_count": 50,
                "total_favorited": 5000,
                "video_count": 200,
            },
        },
        "music": {
            "title": "测试背景音乐",
        },
        "video": {
            "duration": 15000,
            "cover": {
                "url_list": ["https://example.com/cover.jpg"],
            },
            "bit_rate": [
                {
                    "bit_rate": 2000000,
                    "play_addr": {
                        "url_list": [
                            "https://example.com/video_high.mp4",
                        ],
                    },
                },
                {
                    "bit_rate": 1000000,
                    "play_addr": {
                        "url_list": [
                            "https://example.com/video_low.mp4",
                        ],
                    },
                },
            ],
            "download_addr": {
                "url_list": ["https://example.com/video_download.mp4"],
            },
        },
        "text_extra": [
            {"hashtag_name": "搞笑"},
            {"hashtag_name": "日常"},
        ],
    }


@pytest.fixture
def sample_aweme_watermark(sample_aweme):
    """Sample aweme with watermarked URLs."""
    import copy
    aweme = copy.deepcopy(sample_aweme)
    for br in aweme["video"]["bit_rate"]:
        br["play_addr"]["url_list"] = [
            "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=xxx"
        ]
    return aweme


@pytest.fixture
def sample_video_info():
    """Create a minimal VideoInfo for testing."""
    from douyin_downloader.models import VideoInfo, AuthorInfo
    return VideoInfo(
        video_id="7433177272075078975",
        url="https://www.douyin.com/video/7433177272075078975",
        title="测试视频",
        tags=["搞笑", "日常"],
        like_count=1000,
        comment_count=50,
        share_count=20,
        collect_count=30,
        view_count=10000,
        duration_ms=30000,
        cover_url="https://example.com/cover.jpg",
        download_url="https://example.com/video.mp4",
        author=AuthorInfo(
            user_id="123456789",
            nickname="测试作者",
            follower_count=5000,
        ),
        music_title="背景音乐",
        create_time=1735689600,
    )


@pytest.fixture(autouse=True)
def clean_env():
    """Remove test-related env vars before and after each test."""
    test_vars = [k for k in os.environ if k.startswith("DOUYIN_")]
    saved = {k: os.environ[k] for k in test_vars}
    for k in test_vars:
        del os.environ[k]
    yield
    for k in test_vars:
        if k in os.environ:
            del os.environ[k]
    os.environ.update(saved)
