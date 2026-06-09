"""
Async video file downloader using aiohttp.

Downloads video files from CDN URLs with concurrency control,
retry logic, and progress tracking.
"""

import asyncio
import logging
import os
import re
import time
from pathlib import Path
from typing import Optional

import aiohttp

from .config import Settings
from .models import VideoInfo
from .rate_limiter import TokenBucket

logger = logging.getLogger(__name__)


def sanitize_filename(name: str, max_length: int = 200) -> str:
    """
    Sanitize a string for use as a filename.

    Removes characters that are illegal in filenames across platforms.
    """
    # Replace problematic characters
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    # Remove leading/trailing whitespace and dots
    name = name.strip().strip(".")
    # Collapse multiple spaces/underscores
    name = re.sub(r"_{2,}", "_", name)
    name = re.sub(r"\s{2,}", " ", name)
    # Truncate
    if len(name) > max_length:
        name = name[:max_length - 3] + "..."
    return name or "untitled"


class VideoDownloader:
    """
    Downloads video files asynchronously with retry support.

    Features:
    - Concurrent downloads (configurable)
    - Retry with exponential backoff
    - Skip existing files
    - File size limit enforcement
    """

    def __init__(self, config: Settings):
        self._config = config
        self._download_dir = Path(config.download.directory)
        self._download_dir.mkdir(parents=True, exist_ok=True)
        self._rate_limiter = TokenBucket(
            rate=config.rate_limit.video_download,
            burst=config.rate_limit.video_download_burst,
        )
        self._semaphore = asyncio.Semaphore(config.download.concurrency)

    def _build_filename(self, video: VideoInfo) -> str:
        """Build a sanitized filename for the video."""
        template = self._config.download.file_name_template
        author_name = video.author.nickname if video.author else "unknown"
        title = video.title or f"video_{video.video_id}"

        filename = template.format(
            author=sanitize_filename(author_name, max_length=50),
            title=sanitize_filename(title, max_length=150),
            id=video.video_id,
        )
        return f"{filename}.mp4"

    def _should_skip(self, filepath: Path) -> bool:
        """Check if we should skip downloading (file exists)."""
        if not self._config.download.skip_existing:
            return False
        return filepath.exists() and filepath.stat().st_size > 0

    async def download(self, video: VideoInfo) -> Optional[Path]:
        """
        Download a single video.

        Args:
            video: VideoInfo with a valid download_url.

        Returns:
            Path to the downloaded file, or None if download failed/skipped.
        """
        if not video.download_url:
            logger.warning(f"No download URL for video {video.video_id}")
            return None

        filename = self._build_filename(video)
        filepath = self._download_dir / filename

        if self._should_skip(filepath):
            logger.info(f"Skipping (exists): {filename}")
            return filepath

        # Rate limit
        await self._rate_limiter.acquire()

        # Semaphore for concurrency control
        async with self._semaphore:
            return await self._download_with_retry(video, filepath)

    async def _download_with_retry(
        self, video: VideoInfo, filepath: Path
    ) -> Optional[Path]:
        """Download with retry logic."""
        max_retries = self._config.download.retries
        timeout = aiohttp.ClientTimeout(total=self._config.download.timeout)
        base_delay = self._config.download.retry_delay

        for attempt in range(1, max_retries + 1):
            try:
                return await self._do_download(video.download_url, filepath, timeout)
            except aiohttp.ClientError as e:
                logger.warning(
                    f"Download attempt {attempt}/{max_retries} failed "
                    f"for {video.video_id}: {e}"
                )
                if attempt < max_retries:
                    delay = base_delay * (2 ** (attempt - 1))
                    await asyncio.sleep(delay)
                else:
                    logger.error(
                        f"Download failed after {max_retries} attempts: "
                        f"{video.video_id}"
                    )
            except Exception as e:
                logger.error(f"Unexpected error downloading {video.video_id}: {e}")
                break

        return None

    async def _do_download(
        self, url: str, filepath: Path, timeout: aiohttp.ClientTimeout
    ) -> Optional[Path]:
        """Perform a single download attempt."""
        max_size = self._config.limits.max_file_size_mb * 1024 * 1024

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.douyin.com/",
            "Accept": "*/*",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
        }

        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, headers=headers) as response:
                if response.status == 403:
                    raise aiohttp.ClientError("403 Forbidden (URL may have expired)")
                if response.status != 200:
                    raise aiohttp.ClientError(f"HTTP {response.status}")

                # Check content length
                content_length = response.headers.get("Content-Length")
                if content_length and int(content_length) > max_size:
                    logger.warning(
                        f"Skipping {filepath.name}: size {int(content_length)} "
                        f"exceeds limit {max_size} bytes"
                    )
                    return None

                # Stream to file
                downloaded = 0
                with open(filepath, "wb") as f:
                    async for chunk in response.content.iter_chunked(1024 * 1024):
                        f.write(chunk)
                        downloaded += len(chunk)
                        if downloaded > max_size:
                            f.close()
                            filepath.unlink()
                            logger.warning(
                                f"Skipping {filepath.name}: exceeded size limit"
                            )
                            return None

                logger.info(f"Downloaded: {filepath.name} ({downloaded / 1024 / 1024:.1f} MB)")
                return filepath

    async def download_many(
        self, videos: list[VideoInfo]
    ) -> list[tuple[VideoInfo, Optional[Path]]]:
        """
        Download multiple videos concurrently.

        Args:
            videos: List of VideoInfo objects with download URLs.

        Returns:
            List of (VideoInfo, Path | None) tuples.
        """
        tasks = [self.download(v) for v in videos]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        output: list[tuple[VideoInfo, Optional[Path]]] = []
        for video, result in zip(videos, results):
            if isinstance(result, Exception):
                logger.error(f"Download error for {video.video_id}: {result}")
                output.append((video, None))
            else:
                output.append((video, result))

        return output
