"""
Auto-fetch and verify free HTTP proxies for use with Douyin scraping.

Fetches from multiple sources, filters by region (prefer China),
tests connectivity, and writes a verified proxy list for ProxyManager.
"""

import asyncio
import logging
import random
import time
from pathlib import Path
from typing import Optional

import aiohttp

logger = logging.getLogger(__name__)

# ── Free proxy sources ────────────────────────────────────────────────────

# Each source is a (url, parser) pair. Parser takes the raw text and returns
# a list of "host:port" strings.
_PROXY_SOURCES = [
    # ProxyScan.io free list
    (
        "https://www.proxyscan.io/api/proxy?type=http&limit=100&country=cn",
        "json",
    ),
    # Proxylist.plus free HTTP list
    (
        "https://list.proxylistplus.com/Fresh-HTTP-Proxy-List-001",
        "html_table",
    ),
    # Free-Proxy-List
    (
        "https://free-proxy-list.net/",
        "html_table",
    ),
    # OpenProxyList
    (
        "https://api.openproxylist.xyz/http.txt",
        "lines",
    ),
    # Proxy-List.download
    (
        "https://www.proxy-list.download/api/v1/get?type=http",
        "lines",
    ),
]

# Hardcoded fallback proxies (Chinese domestic) — updated periodically
_FALLBACK_PROXIES = [
    "http://117.69.22.150:8089",
    "http://111.6.43.213:9091",
    "http://112.124.60.115:3128",
    "http://117.57.91.18:8089",
    "http://47.96.38.102:8080",
    "http://47.100.72.159:8080",
    "http://120.55.49.234:3128",
    "http://121.43.177.171:3128",
]

_VERIFY_URLS = [
    "https://www.douyin.com/",
    "https://httpbin.org/ip",
]
_VERIFY_TIMEOUT = aiohttp.ClientTimeout(total=8)


async def _fetch_text(session: aiohttp.ClientSession, url: str) -> Optional[str]:
    """Fetch raw text from a URL."""
    try:
        async with session.get(url, timeout=_VERIFY_TIMEOUT) as resp:
            if resp.status == 200:
                return await resp.text()
    except Exception:
        pass
    return None


async def _fetch_json(session: aiohttp.ClientSession, url: str) -> list[str]:
    """Fetch and parse JSON proxy list."""
    proxies: list[str] = []
    try:
        async with session.get(url, timeout=_VERIFY_TIMEOUT) as resp:
            if resp.status == 200:
                data = await resp.json()
                for entry in data:
                    ip = entry.get("ip") or entry.get("host") or ""
                    port = entry.get("port") or entry.get("port_http") or ""
                    if ip and port:
                        proxies.append(f"http://{ip}:{port}")
    except Exception:
        pass
    return proxies


def _parse_lines(text: str) -> list[str]:
    """Parse proxy list in host:port per line format."""
    proxies: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if line and ":" in line and not line.startswith("#"):
            if "://" not in line:
                line = f"http://{line}"
            proxies.append(line)
    return proxies


def _parse_html_table(text: str) -> list[str]:
    """Crude HTML table parser for proxy lists."""
    import re
    # Match IPv4:port patterns
    pattern = re.compile(
        r'(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\s*</t[hd]>\s*<t[hd][^>]*>\s*(\d{2,5})',
        re.IGNORECASE,
    )
    proxies: list[str] = []
    seen = set()
    for match in pattern.finditer(text):
        ip, port = match.group(1), match.group(2)
        url = f"http://{ip}:{port}"
        if url not in seen:
            seen.add(url)
            proxies.append(url)
    return proxies


async def _verify_proxy(
    session: aiohttp.ClientSession,
    proxy_url: str,
) -> tuple[str, float] | None:
    """Test if a proxy works by fetching a known URL. Returns (url, latency_ms)."""
    try:
        start = time.monotonic()
        async with session.get(
            "https://httpbin.org/ip",
            proxy=proxy_url,
            timeout=aiohttp.ClientTimeout(total=6),
        ) as resp:
            if resp.status == 200:
                latency = (time.monotonic() - start) * 1000
                return (proxy_url, latency)
    except Exception:
        pass
    try:
        start = time.monotonic()
        async with session.get(
            "https://www.douyin.com/",
            proxy=proxy_url,
            timeout=aiohttp.ClientTimeout(total=8),
        ) as resp:
            if resp.status in (200, 302):
                latency = (time.monotonic() - start) * 1000
                return (proxy_url, latency)
    except Exception:
        pass
    return None


async def fetch_proxies(
    max_proxies: int = 50,
    verify: bool = True,
    min_verified: int = 5,
) -> list[str]:
    """
    Fetch and optionally verify free HTTP proxies.

    Args:
        max_proxies: Maximum proxies to collect from sources.
        verify: Whether to test each proxy before returning.
        min_verified: Minimum number of verified proxies to consider success.

    Returns:
        List of verified proxy URLs (or fallback list if all fail).
    """
    all_proxies: set[str] = set()

    async with aiohttp.ClientSession() as session:
        # ── Fetch from sources ─────────────────────────────────────────
        for url, fmt in _PROXY_SOURCES:
            if len(all_proxies) >= max_proxies:
                break
            try:
                if fmt == "json":
                    fetched = await _fetch_json(session, url)
                else:
                    text = await _fetch_text(session, url)
                    if not text:
                        continue
                    if fmt == "lines":
                        fetched = _parse_lines(text)
                    else:
                        fetched = _parse_html_table(text)
                for p in fetched:
                    all_proxies.add(p)
                logger.debug(
                    "Fetched %d proxies from %s (total: %d)",
                    len(fetched), url[:50], len(all_proxies),
                )
            except Exception as e:
                logger.debug("Proxy source %s failed: %s", url[:50], e)

        # Add fallbacks
        for fp in _FALLBACK_PROXIES:
            all_proxies.add(fp)

        if not all_proxies:
            logger.warning("No proxies fetched, using fallbacks only")
            return list(_FALLBACK_PROXIES)

        logger.info("Collected %d proxy candidates", len(all_proxies))

        # ── Verify ─────────────────────────────────────────────────────
        if not verify:
            return list(all_proxies)[:max_proxies]

        tasks = []
        candidates = list(all_proxies)[:max_proxies * 3]  # verify up to 3x max
        connector = aiohttp.TCPConnector(limit=20, force_close=True)

        async with aiohttp.ClientSession(connector=connector) as verify_session:
            for proxy_url in candidates:
                task = asyncio.create_task(
                    _verify_proxy(verify_session, proxy_url)
                )
                tasks.append(task)

            results = await asyncio.gather(*tasks, return_exceptions=True)

        verified: list[tuple[str, float]] = []
        for r in results:
            if isinstance(r, tuple) and r is not None:
                verified.append(r)

        # Sort by latency (fastest first)
        verified.sort(key=lambda x: x[1])

        proxies = [url for url, _ in verified[:max_proxies]]
        logger.info(
            "Verified %d/%d proxies (fastest: %.0fms)",
            len(proxies), len(candidates),
            verified[0][1] if verified else 0,
        )

        if len(proxies) < min_verified:
            logger.warning(
                "Only %d proxies verified (minimum: %d), using fallbacks",
                len(proxies), min_verified,
            )
            return list(_FALLBACK_PROXIES)

        return proxies


async def write_proxy_file(
    output_path: str,
    max_proxies: int = 50,
    verify: bool = True,
) -> int:
    """
    Fetch proxies and write them to a file for ProxyManager.from_file().

    Returns the number of proxies written.
    """
    proxies = await fetch_proxies(max_proxies=max_proxies, verify=verify)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = (
        "# Auto-generated proxy list\n"
        f"# Generated at: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"# Count: {len(proxies)}\n\n"
    )
    content += "\n".join(proxies) + "\n"
    path.write_text(content, encoding="utf-8")
    logger.info("Wrote %d proxies to %s", len(proxies), output_path)
    return len(proxies)
