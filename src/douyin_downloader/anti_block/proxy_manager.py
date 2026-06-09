"""
Proxy pool management with rotation and health tracking.

Supports HTTP, HTTPS, and SOCKS5 proxies loaded from a file
(one proxy URL per line).
"""

import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional


@dataclass
class ProxyEntry:
    """A single proxy with health state."""
    url: str
    protocol: str  # "http", "https", "socks5"
    failures: int = 0
    cooldown_until: float = 0.0
    total_uses: int = 0

    @property
    def is_available(self) -> bool:
        """Whether the proxy is currently available for use."""
        return time.monotonic() >= self.cooldown_until

    def mark_success(self):
        """Record a successful use."""
        self.total_uses += 1
        self.failures = max(0, self.failures - 1)

    def mark_failure(self, cooldown_seconds: int = 600):
        """Mark proxy as failed and put it in cooldown."""
        self.failures += 1
        # Exponential backoff for repeated failures
        backoff = cooldown_seconds * (2 ** (self.failures - 1))
        self.cooldown_until = time.monotonic() + min(backoff, 3600)

    def to_playwright_proxy(self) -> dict[str, str]:
        """Convert to Playwright proxy config."""
        return {"server": self.url}


class ProxyManager:
    """
    Manages a pool of proxies with rotation strategies.

    Supported strategies:
    - round_robin: Cycle through proxies in order
    - random: Pick a random available proxy
    - sticky: Use the same proxy until it fails
    """

    def __init__(
        self,
        proxy_list: Optional[list[str]] = None,
        strategy: Literal["round_robin", "random", "sticky"] = "round_robin",
        cooldown_seconds: int = 600,
    ):
        """
        Args:
            proxy_list: List of proxy URLs (e.g. "http://user:pass@host:port").
            strategy: Rotation strategy.
            cooldown_seconds: How long to ban a proxy after failure.
        """
        self._entries: list[ProxyEntry] = []
        self._strategy = strategy
        self._cooldown = cooldown_seconds
        self._index = 0  # for round_robin

        if proxy_list:
            for url in proxy_list:
                self._entries.append(self._parse_proxy(url))

    @staticmethod
    def _parse_proxy(url: str) -> ProxyEntry:
        """Determine protocol from proxy URL."""
        url_lower = url.lower()
        if url_lower.startswith("socks5://"):
            protocol = "socks5"
        elif url_lower.startswith("https://"):
            protocol = "https"
        elif url_lower.startswith("http://"):
            protocol = "http"
        else:
            # Assume http if no scheme
            url = f"http://{url}"
            protocol = "http"
        return ProxyEntry(url=url, protocol=protocol)

    @classmethod
    def from_file(
        cls,
        proxy_file: str,
        strategy: Literal["round_robin", "random", "sticky"] = "round_robin",
        cooldown_seconds: int = 600,
    ) -> "ProxyManager":
        """
        Load proxies from a file (one URL per line, # for comments).

        Args:
            proxy_file: Path to the proxy list file.
            strategy: Rotation strategy.
            cooldown_seconds: Proxy cooldown duration in seconds.
        """
        path = Path(proxy_file)
        if not path.exists():
            raise FileNotFoundError(f"Proxy file not found: {proxy_file}")

        proxies: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                proxies.append(line)

        return cls(proxy_list=proxies, strategy=strategy,
                   cooldown_seconds=cooldown_seconds)

    @property
    def proxy_count(self) -> int:
        """Total number of proxies in the pool."""
        return len(self._entries)

    @property
    def available_count(self) -> int:
        """Number of currently available proxies."""
        return sum(1 for e in self._entries if e.is_available)

    def get_proxy(self) -> Optional[str]:
        """
        Get the next available proxy according to the strategy.

        Returns:
            Proxy URL string, or None if no proxy is configured / all are in cooldown.
        """
        available = [e for e in self._entries if e.is_available]
        if not available:
            return None

        if self._strategy == "random":
            entry = random.choice(available)
        elif self._strategy == "round_robin":
            # Cycle through available proxies
            available.sort(key=lambda e: e.url)  # stable order
            entry = available[self._index % len(available)]
            self._index += 1
        else:  # sticky
            entry = available[0]

        return entry.url

    def get_playwright_proxy(self) -> Optional[dict[str, str]]:
        """Get proxy config for Playwright context."""
        proxy_url = self.get_proxy()
        if proxy_url is None:
            return None

        # Find the entry
        for e in self._entries:
            if e.url == proxy_url:
                return e.to_playwright_proxy()
        return {"server": proxy_url}

    def report_success(self, proxy_url: str):
        """Report a successful request through a proxy."""
        for e in self._entries:
            if e.url == proxy_url:
                e.mark_success()
                return

    def report_failure(self, proxy_url: str):
        """Report a failed request through a proxy (triggers cooldown)."""
        for e in self._entries:
            if e.url == proxy_url:
                e.mark_failure(self._cooldown)
                return

    def get_stats(self) -> dict:
        """Get proxy pool statistics."""
        return {
            "total": len(self._entries),
            "available": self.available_count,
            "entries": [
                {
                    "url": e.url,
                    "failures": e.failures,
                    "available": e.is_available,
                    "total_uses": e.total_uses,
                }
                for e in self._entries
            ],
        }
