"""
Douyin URL detection and classification.

Identifies the type of Douyin page from a URL and extracts the relevant
identifier (video_id, user_id, search keyword, topic_id, music_id).
"""

import re
from urllib.parse import unquote, urlparse

from .models import PageType, ParsedURL

# ── URL pattern definitions ─────────────────────────────────────────────────
# Ordered by priority: more specific patterns first, generic later

_SHORT_LINK_RE = re.compile(
    r"^https?://v\.douyin\.com/([a-zA-Z0-9]+)/?",
    re.IGNORECASE,
)

_SINGLE_VIDEO_RE = re.compile(
    r"^https?://(?:www\.)?douyin\.com/(?:video|note)/(\d+)",
    re.IGNORECASE,
)

# Also match share links like douyin.com/video/123?previous_page=...
_USER_PROFILE_RE = re.compile(
    r"^https?://(?:www\.)?douyin\.com/user/([a-zA-Z0-9_-]+)",
    re.IGNORECASE,
)

_SEARCH_RE = re.compile(
    r"^https?://(?:www\.)?douyin\.com/search/(.+?)(?:\?|$)",
    re.IGNORECASE,
)

_TOPIC_RE = re.compile(
    r"^https?://(?:www\.)?douyin\.com/topic/(\d+)",
    re.IGNORECASE,
)

_MUSIC_RE = re.compile(
    r"^https?://(?:www\.)?douyin\.com/music/(\d+)",
    re.IGNORECASE,
)

# Generic douyin.com URL — could be a user MS4wLjAB... format in path
_GENERIC_USER_RE = re.compile(
    r"^https?://(?:www\.)?douyin\.com/(MS4wLjAB[a-zA-Z0-9_-]+)",
    re.IGNORECASE,
)


def _is_douyin_url(url: str) -> bool:
    """Check if a URL belongs to Douyin's domain."""
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname or ""
        return (
            hostname == "douyin.com"
            or hostname.endswith(".douyin.com")
            or hostname == "v.douyin.com"
        )
    except Exception:
        return False


def parse(url: str) -> ParsedURL:
    """
    Parse a Douyin URL and determine its page type.

    Args:
        url: Raw URL string (with or without https:// prefix).

    Returns:
        ParsedURL with page_type, identifier, and original_url.

    Raises:
        ValueError: If URL is not recognized as a Douyin URL.
    """
    # Normalize: ensure https:// prefix
    url = url.strip()
    if not url.startswith("http"):
        url = f"https://{url}"

    if not _is_douyin_url(url):
        raise ValueError(
            f"Not a recognized Douyin URL: {url}\n"
            f"Expected: douyin.com or v.douyin.com domains."
        )

    # Check patterns in priority order

    # 1. Short link: v.douyin.com/{code}
    m = _SHORT_LINK_RE.match(url)
    if m:
        return ParsedURL(
            page_type=PageType.SHORT_LINK,
            identifier=m.group(1),
            original_url=url,
        )

    # 2. Single video: douyin.com/video/{id} or douyin.com/note/{id}
    m = _SINGLE_VIDEO_RE.match(url)
    if m:
        return ParsedURL(
            page_type=PageType.SINGLE_VIDEO,
            identifier=m.group(1),
            original_url=url,
        )

    # 3. User profile: douyin.com/user/{id}
    m = _USER_PROFILE_RE.match(url)
    if m:
        return ParsedURL(
            page_type=PageType.USER_PROFILE,
            identifier=m.group(1),
            original_url=url,
        )

    # 4. Search: douyin.com/search/{keyword}
    m = _SEARCH_RE.match(url)
    if m:
        keyword = unquote(m.group(1)).strip()
        if not keyword:
            raise ValueError(f"Empty search keyword in URL: {url}")
        return ParsedURL(
            page_type=PageType.SEARCH,
            identifier=keyword,
            original_url=url,
        )

    # 5. Topic / hashtag: douyin.com/topic/{id}
    m = _TOPIC_RE.match(url)
    if m:
        return ParsedURL(
            page_type=PageType.TOPIC,
            identifier=m.group(1),
            original_url=url,
        )

    # 6. Music: douyin.com/music/{id}
    m = _MUSIC_RE.match(url)
    if m:
        return ParsedURL(
            page_type=PageType.MUSIC,
            identifier=m.group(1),
            original_url=url,
        )

    # 7. Generic douyin.com/{MS4wLjAB...} — treat as user profile
    m = _GENERIC_USER_RE.match(url)
    if m:
        return ParsedURL(
            page_type=PageType.USER_PROFILE,
            identifier=m.group(1),
            original_url=url,
        )

    raise ValueError(
        f"Cannot classify Douyin URL: {url}\n"
        f"Supported formats:\n"
        f"  - v.douyin.com/{{short_code}}\n"
        f"  - www.douyin.com/video/{{video_id}}\n"
        f"  - www.douyin.com/user/{{user_id}}\n"
        f"  - www.douyin.com/search/{{keyword}}\n"
        f"  - www.douyin.com/topic/{{topic_id}}\n"
        f"  - www.douyin.com/music/{{music_id}}"
    )


def get_page_url(parsed: ParsedURL) -> str:
    """
    Build the full page URL for a parsed URL.

    Args:
        parsed: A ParsedURL instance.

    Returns:
        Full URL string for the page.
    """
    if parsed.resolved_url:
        return parsed.resolved_url

    mapping = {
        PageType.SINGLE_VIDEO: f"https://www.douyin.com/video/{parsed.identifier}",
        PageType.USER_PROFILE: f"https://www.douyin.com/user/{parsed.identifier}",
        PageType.SEARCH: f"https://www.douyin.com/search/{parsed.identifier}",
        PageType.TOPIC: f"https://www.douyin.com/topic/{parsed.identifier}",
        PageType.MUSIC: f"https://www.douyin.com/music/{parsed.identifier}",
    }

    url = mapping.get(parsed.page_type)
    if url is None:
        raise ValueError(f"Cannot build URL for page type: {parsed.page_type}")

    return url
