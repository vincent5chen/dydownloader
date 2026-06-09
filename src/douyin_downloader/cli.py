"""
CLI entry point for the Douyin Video Downloader.

Usage:
    douyin-dl [OPTIONS] URL [URL...]
    python -m douyin_downloader [OPTIONS] URL [URL...]
"""

import asyncio
import logging
import sys
from pathlib import Path
from typing import Optional

import click

from . import __version__
from .config import Settings, load_config, write_default_config
from .engine import Engine


def setup_logging(level: str, log_format: str = "rich", log_file: Optional[str] = None):
    """Configure logging based on CLI options."""
    log_level = getattr(logging, level.upper(), logging.INFO)

    handlers: list[logging.Handler] = []

    # Console handler
    if log_format == "rich":
        try:
            from rich.logging import RichHandler
            handlers.append(RichHandler(rich_tracebacks=True, show_time=False))
        except ImportError:
            handlers.append(logging.StreamHandler())
    else:
        handlers.append(logging.StreamHandler())

    # File handler
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))

    logging.basicConfig(
        level=log_level,
        format="%(message)s" if log_format == "rich" else "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


@click.command(
    name="douyin-dl",
    help="Douyin (抖音) Video Parser & Downloader — extract metadata and download videos.",
)
@click.argument("urls", nargs=-1, required=True)
@click.option(
    "-o", "--output",
    type=click.Path(file_okay=False, path_type=Path),
    default="./output",
    help="Output directory for Excel file (default: ./output)",
    show_default=True,
)
@click.option(
    "-d", "--download-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default="./videos",
    help="Directory for downloaded videos (default: ./videos)",
    show_default=True,
)
@click.option(
    "--download/--no-download",
    default=True,
    help="Download video files (default: --download)",
    show_default=True,
)
@click.option(
    "--max-videos",
    type=int,
    default=0,
    help="Maximum videos to process per URL (0 = unlimited)",
    show_default=True,
)
@click.option(
    "--headless/--no-headless",
    default=True,
    help="Run browser in headless mode (default: --headless)",
    show_default=True,
)
@click.option(
    "-p", "--proxy-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="File with proxy URLs, one per line (http://host:port or socks5://host:port)",
)
@click.option(
    "--browser",
    type=click.Choice(["firefox", "chromium", "webkit"]),
    default="firefox",
    help="Browser engine to use (default: firefox)",
    show_default=True,
)
@click.option(
    "-c", "--config",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Path to YAML config file",
)
@click.option(
    "--concurrency",
    type=int,
    default=3,
    help="Number of concurrent downloads (default: 3)",
    show_default=True,
)
@click.option(
    "--timeout",
    type=int,
    default=30,
    help="Page load timeout in seconds (default: 30)",
    show_default=True,
)
@click.option(
    "--retries",
    type=int,
    default=3,
    help="Max download retries (default: 3)",
    show_default=True,
)
@click.option(
    "--log-level",
    type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"]),
    default="INFO",
    help="Log level (default: INFO)",
    show_default=True,
)
@click.option(
    "--init-config",
    is_flag=True,
    default=False,
    help="Write a default config.yaml to the current directory and exit.",
)
@click.version_option(version=__version__, prog_name="douyin-dl")
def main(
    urls: tuple[str, ...],
    output: Path,
    download_dir: Path,
    download: bool,
    max_videos: int,
    headless: bool,
    proxy_file: Optional[Path],
    browser: str,
    config: Optional[Path],
    concurrency: int,
    timeout: int,
    retries: int,
    log_level: str,
    init_config: bool,
):
    """Douyin Video Downloader — process one or more Douyin URLs."""
    # Handle --init-config
    if init_config:
        p = write_default_config()
        click.echo(f"✓ Default configuration written to: {p}")
        return

    # Setup logging
    setup_logging(log_level)

    # Load configuration
    if config:
        settings = load_config(str(config))
    else:
        settings = Settings()

    # Override with CLI options
    settings.browser.engine = browser
    settings.browser.headless = headless
    settings.browser.timeout_ms = timeout * 1000
    settings.output.directory = str(output)
    settings.download.enabled = download
    settings.download.directory = str(download_dir)
    settings.download.concurrency = concurrency
    settings.download.retries = retries
    settings.extraction.max_videos_per_url = max_videos

    if proxy_file:
        settings.anti_block.proxy_file = str(proxy_file)

    # Validate URLs
    if not urls:
        click.echo("Error: At least one URL is required.", err=True)
        sys.exit(1)

    # Run engine
    engine = Engine(settings)

    async def run_all():
        results = []
        for i, url in enumerate(urls, 1):
            if len(urls) > 1:
                click.echo(f"\n{'='*60}")
                click.echo(f"Processing URL {i}/{len(urls)}: {url}")
                click.echo(f"{'='*60}\n")
            result = await engine.run(url)
            results.append(result)
        return results

    results = asyncio.run(run_all())

    # Exit code
    all_success = all(r.success for r in results)
    sys.exit(0 if all_success else 1)


if __name__ == "__main__":
    main()
