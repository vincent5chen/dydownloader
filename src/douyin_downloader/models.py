"""
Data models for Douyin video information.
"""

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional


class PageType(Enum):
    """Type of Douyin page identified from URL."""
    SHORT_LINK = auto()      # v.douyin.com/xxx — needs resolution
    SINGLE_VIDEO = auto()    # www.douyin.com/video/{id}
    USER_PROFILE = auto()    # www.douyin.com/user/{id}
    SEARCH = auto()          # www.douyin.com/search/{keyword}
    TOPIC = auto()           # www.douyin.com/topic/{id}
    MUSIC = auto()           # www.douyin.com/music/{id}


@dataclass
class ParsedURL:
    """Result of parsing a Douyin URL."""
    page_type: PageType
    identifier: str           # video_id, user_id, keyword, topic_id, or music_id
    original_url: str
    resolved_url: Optional[str] = None  # set after short link resolution


@dataclass
class AuthorInfo:
    """Information about a video author/creator."""
    user_id: str = ""
    nickname: str = ""
    signature: str = ""
    avatar_url: str = ""
    follower_count: int = 0
    following_count: int = 0
    total_favorited: int = 0
    video_count: int = 0


@dataclass
class VideoInfo:
    """Complete information about a Douyin video."""
    video_id: str = ""
    url: str = ""
    title: str = ""
    tags: list[str] = field(default_factory=list)
    like_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    collect_count: int = 0
    view_count: int = 0
    duration_ms: int = 0
    cover_url: str = ""
    download_url: str = ""       # highest quality video CDN URL
    author: Optional[AuthorInfo] = None
    music_title: Optional[str] = None
    create_time: int = 0         # unix timestamp
    local_path: Optional[str] = None  # set after download

    @property
    def duration_seconds(self) -> float:
        """Duration in seconds."""
        return self.duration_ms / 1000.0

    @property
    def formatted_duration(self) -> str:
        """Duration formatted as MM:SS."""
        total_seconds = int(self.duration_ms / 1000)
        minutes, seconds = divmod(total_seconds, 60)
        return f"{minutes}:{seconds:02d}"
