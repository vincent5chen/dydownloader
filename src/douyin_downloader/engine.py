"""
Central orchestrator for the Douyin downloader.

Ties together URL parsing, session management, extraction,
downloading, and Excel export.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeRemainingColumn,
)
from rich.table import Table
from rich.text import Text

from .config import Settings
from .database import VideoRepository
from .downloader import VideoDownloader
from .excel_exporter import ExcelExporter
from .extractors.factory import create_extractor
from .models import PageType, ParsedURL, VideoInfo
from .rate_limiter import AdaptiveRateLimiter
from .session_manager import SessionManager
from .url_parser import get_page_url, parse as parse_url

logger = logging.getLogger(__name__)


@dataclass
class RunResult:
    """Summary of an extraction run."""
    url: str
    page_type: PageType
    videos_processed: int = 0
    videos_downloaded: int = 0
    videos_failed: int = 0
    excel_path: Optional[Path] = None
    errors: list[str] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    success: bool = True


class Engine:
    """
    Central orchestrator for the Douyin downloader.

    Usage:
        config = load_config()
        engine = Engine(config)
        result = await engine.run("https://www.douyin.com/video/123456")
    """

    def __init__(self, config: Settings):
        self._config = config
        self._console = Console()
        self._session: Optional[SessionManager] = None
        self._downloader: Optional[VideoDownloader] = None

    async def run(self, url: str) -> RunResult:
        """
        Process a single Douyin URL from start to finish.

        Args:
            url: A Douyin URL to process.

        Returns:
            RunResult with summary statistics.
        """
        start_time = time.monotonic()
        result = RunResult(url=url, page_type=PageType.SINGLE_VIDEO)
        task_name = None   # set after DB init
        db_repo = None

        try:
            # Step 1: Parse URL
            parsed = parse_url(url)
            logger.info(f"Parsed URL: type={parsed.page_type.name}, id={parsed.identifier}")

        except ValueError as e:
            result.success = False
            result.errors.append(str(e))
            return result

        # Step 2: Start session
        self._session = SessionManager(self._config)
        await self._session.start()

        try:
            # Step 3: Resolve short link if needed
            if parsed.page_type == PageType.SHORT_LINK:
                resolved = await self._session.resolve_short_link(parsed.original_url)
                parsed = parse_url(resolved)
                logger.info(f"Resolved to: type={parsed.page_type.name}, id={parsed.identifier}")

            result.page_type = parsed.page_type

            # Step 4: Get page URL and navigate
            page_url = get_page_url(parsed)
            page = await self._session.get_page()
            await page.goto(page_url, wait_until="domcontentloaded")

            # Step 5: Create rate limiter
            rate_limiter = AdaptiveRateLimiter(
                rate=self._config.rate_limit.page_navigation,
                burst=self._config.rate_limit.page_navigation_burst,
                min_delay=self._config.rate_limit.human_delay_min,
                max_delay=self._config.rate_limit.human_delay_max,
            )

            # Step 6: Create extractor
            extractor = create_extractor(
                page_type=parsed.page_type,
                page=page,
                config=self._config,
                rate_limiter=rate_limiter,
                browser_context=self._session.context,
            )

            # Step 7: Set up exporters and downloader
            output_dir = Path(self._config.output.directory)
            output_dir.mkdir(parents=True, exist_ok=True)

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            excel_name = f"{self._config.output.excel_prefix}_{timestamp}.xlsx"
            excel_path = output_dir / excel_name

            exporter = ExcelExporter(output_path=excel_path)
            self._downloader = VideoDownloader(self._config)

            # Step 8: Extract and process
            videos: list[VideoInfo] = []
            # Initialize database repository for CLI mode
            task_name = parsed.identifier[:32] if parsed.identifier else "cli_task"
            db_repo = VideoRepository()
            try:
                db_repo.create_task(
                    task_name,
                    parsed.original_url,
                    page_type=parsed.page_type.name,
                    status="running",
                )
            except Exception as e:
                logger.warning(f"Failed to create DB task: {e}")
                task_name = None

            async for video_info in extractor.extract():
                videos.append(video_info)
                exporter.add_video(video_info)
                result.videos_processed += 1

                # Save to database
                if task_name:
                    try:
                        db_repo.save_video(video_info, task_name)
                    except Exception as e:
                        logger.warning(f"Failed to save video to DB: {e}")

                # Progress display
                if result.videos_processed % 5 == 0:
                    self._print_progress(result)

            # Step 9: Download videos
            if self._config.download.enabled and videos:
                self._print_header(parsed, result)
                self._console.print(f"\n[bold]Downloading {len(videos)} videos...[/bold]")

                download_results = await self._downloader.download_many(videos)
                for video, path in download_results:
                    if path:
                        video.local_path = str(path)
                        result.videos_downloaded += 1
                        # Update database
                        if task_name:
                            try:
                                db_repo.update_local_path(
                                    video.video_id, str(path)
                                )
                            except Exception as e:
                                logger.warning(f"Failed to update DB path: {e}")
                    else:
                        result.videos_failed += 1

            # Step 10: Flush Excel
            exporter.flush()
            result.excel_path = excel_path

            # Update database task status
            if task_name:
                try:
                    db_repo.update_task_status(
                        task_name, "completed",
                        videos_found=result.videos_processed,
                        videos_downloaded=result.videos_downloaded,
                        videos_failed=result.videos_failed,
                        excel_path=str(excel_path),
                    )
                except Exception as e:
                    logger.warning(f"Failed to update DB task: {e}")
                db_repo.close()

            # Step 11: Save cookies for future use
            await self._session.save_cookies()

        except Exception as e:
            logger.error(f"Run error: {e}", exc_info=True)
            result.success = False
            result.errors.append(str(e))
            # Update database
            if task_name:
                try:
                    db_repo.update_task_status(task_name, "failed", error=str(e))
                except Exception:
                    pass
                db_repo.close()

        finally:
            # Clean up
            if self._session:
                await self._session.stop()

        result.elapsed_seconds = time.monotonic() - start_time
        self._print_summary(result)
        return result

    # ── Display helpers ─────────────────────────────────────────────────────

    def _print_header(self, parsed: ParsedURL, result: RunResult):
        """Print a header panel for the current run."""
        page_type_names = {
            PageType.SINGLE_VIDEO: "🎬 Single Video",
            PageType.USER_PROFILE: "👤 User Profile",
            PageType.SEARCH: "🔍 Search Results",
            PageType.TOPIC: "#️⃣ Topic / Hashtag",
            PageType.MUSIC: "🎵 Music Page",
        }
        type_label = page_type_names.get(parsed.page_type, str(parsed.page_type))

        self._console.print(
            Panel.fit(
                f"[bold cyan]Douyin Downloader[/bold cyan]\n"
                f"URL: {parsed.original_url}\n"
                f"Type: {type_label}",
                border_style="cyan",
            )
        )

    def _print_progress(self, result: RunResult):
        """Print a quick progress update."""
        self._console.print(
            f"  [dim]Extracted {result.videos_processed} videos so far...[/dim]"
        )

    def _print_summary(self, result: RunResult):
        """Print the final summary table."""
        elapsed = result.elapsed_seconds

        table = Table(title="Run Summary", border_style="green")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="white")

        table.add_row("URL", result.url[:80])
        table.add_row("Page Type", result.page_type.name)
        table.add_row("Videos Processed", str(result.videos_processed))

        if self._config.download.enabled:
            table.add_row("Videos Downloaded", f"[green]{result.videos_downloaded}[/green]")
            if result.videos_failed > 0:
                table.add_row("Videos Failed", f"[red]{result.videos_failed}[/red]")

        if result.excel_path:
            table.add_row("Excel File", str(result.excel_path))

        table.add_row("Time Elapsed", f"{elapsed:.1f}s")

        if result.errors:
            table.add_row("Errors", f"[red]{len(result.errors)}[/red]")
            for err in result.errors:
                table.add_row("", Text(err, style="red"))

        self._console.print()
        self._console.print(table)
