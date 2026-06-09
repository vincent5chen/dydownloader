"""
Rotating User-Agent pool for Douyin requests.

Provides a mix of desktop and mobile User-Agent strings to make
requests look like they come from a diverse set of real browsers.
"""

import random
from typing import Optional

# Pool of realistic User-Agent strings covering:
# - Chrome on Windows 10/11, macOS
# - Firefox on Windows, macOS
# - Safari on macOS
# - Chrome on Android, iOS

_DESKTOP_USER_AGENTS = [
    # Chrome 124 on Windows 10
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    # Chrome 124 on Windows 11
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.6367.119 Safari/537.36",
    # Chrome 123 on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    # Chrome 122 on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.6261.129 Safari/537.36",
    # Chrome 121 on Windows 10
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    # Firefox 125 on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
    # Firefox 124 on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:124.0) Gecko/20100101 Firefox/124.0",
    # Firefox 123 on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
    # Safari 17 on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15",
    # Safari 16 on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Safari/605.1.15",
    # Edge 124 on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0",
    # Chrome 120 on Linux
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
]

_MOBILE_USER_AGENTS = [
    # iPhone Safari
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_3_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Mobile/15E148 Safari/604.1",
    # Android Chrome
    "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.6367.82 Mobile Safari/537.36",
    # Android Chrome (Samsung)
    "Mozilla/5.0 (Linux; Android 14; SM-S928B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.6367.82 Mobile Safari/537.36",
    # iPad Safari
    "Mozilla/5.0 (iPad; CPU OS 17_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Mobile/15E148 Safari/604.1",
    # Android Chrome (Xiaomi)
    "Mozilla/5.0 (Linux; Android 13; 23013RK75C) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.6312.80 Mobile Safari/537.36",
    # Android Chrome (Huawei)
    "Mozilla/5.0 (Linux; Android 12; ALN-AL80) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.6261.119 Mobile Safari/537.36",
]

# Combined pool (desktop preferred for main navigation)
_ALL_USER_AGENTS = _DESKTOP_USER_AGENTS + _MOBILE_USER_AGENTS


class UserAgentPool:
    """Manages a pool of User-Agent strings with rotation."""

    def __init__(self, mobile_ratio: float = 0.2):
        """
        Args:
            mobile_ratio: Probability of returning a mobile UA (0.0–1.0).
        """
        self._desktop = list(_DESKTOP_USER_AGENTS)
        self._mobile = list(_MOBILE_USER_AGENTS)
        self._all = list(_ALL_USER_AGENTS)
        self._mobile_ratio = mobile_ratio
        self._last_ua: Optional[str] = None
        self._session_ua: Optional[str] = None

    def random(self, prefer: str = "desktop") -> str:
        """
        Get a random User-Agent string.

        Args:
            prefer: 'desktop', 'mobile', or 'any'.
        """
        if prefer == "desktop":
            return random.choice(self._desktop)
        elif prefer == "mobile":
            return random.choice(self._mobile)
        else:
            return random.choice(self._all)

    def session_ua(self, prefer: str = "desktop") -> str:
        """
        Get a session-sticky User-Agent (same UA for the entire session).
        """
        if self._session_ua is None:
            self._session_ua = self.random(prefer)
        return self._session_ua

    def rotate(self, prefer: str = "desktop") -> str:
        """
        Get a new UA different from the last one returned by rotate().
        """
        available = (
            self._desktop if prefer == "desktop"
            else self._mobile if prefer == "mobile"
            else self._all
        )
        if len(available) <= 1:
            return available[0]
        ua = random.choice(available)
        while ua == self._last_ua:
            ua = random.choice(available)
        self._last_ua = ua
        return ua


# Global pool instance
_pool = UserAgentPool()


def get_random_ua(prefer: str = "desktop") -> str:
    """Get a random User-Agent string."""
    return _pool.random(prefer)


def get_session_ua(prefer: str = "desktop") -> str:
    """Get a session-sticky User-Agent string."""
    return _pool.session_ua(prefer)


def get_rotated_ua(prefer: str = "desktop") -> str:
    """Get a rotated User-Agent string (different from previous)."""
    return _pool.rotate(prefer)
