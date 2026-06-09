"""
Centralized logging with file rotation and in-memory ring buffer.

Features:
- File logging with daily rotation under logs/ directory
- In-memory ring buffer (last 500 entries) for web UI display
- Structured format: [timestamp] [LEVEL] [module] message
- Console output in production-friendly format
"""

import logging
import sys
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

# ── In-memory ring buffer for web UI ────────────────────────────────────────

_MAX_LOG_ENTRIES = 500
_log_buffer: deque[dict] = deque(maxlen=_MAX_LOG_ENTRIES)


class RingBufferHandler(logging.Handler):
    """Handler that stores log entries in a ring buffer for the web UI."""

    def emit(self, record):
        entry = {
            "time": datetime.fromtimestamp(record.created).strftime(
                "%H:%M:%S"
            ),
            "level": record.levelname,
            "name": record.name,
            "message": self.format(record),
        }
        _log_buffer.append(entry)


def get_recent_logs(count: int = 100, level: str = None) -> list[dict]:
    """Return recent log entries, optionally filtered by level."""
    entries = list(_log_buffer)
    if level:
        entries = [e for e in entries if e["level"] == level.upper()]
    return entries[-count:]


def get_log_stats() -> dict:
    """Return log statistics."""
    entries = list(_log_buffer)
    if not entries:
        return {"total": 0, "by_level": {}}
    by_level = {}
    for e in entries:
        by_level[e["level"]] = by_level.get(e["level"], 0) + 1
    return {
        "total": len(entries),
        "by_level": by_level,
        "oldest": entries[0]["time"] if entries else None,
        "newest": entries[-1]["time"] if entries else None,
    }


# ── Setup ───────────────────────────────────────────────────────────────────


def setup_logging(
    log_dir: str = None,
    console_level: str = "INFO",
    file_level: str = "DEBUG",
) -> Path:
    """
    Configure logging for the entire application.

    Args:
        log_dir: Directory for log files. Default: web/logs/
        console_level: Minimum level for console output.
        file_level: Minimum level for file output.

    Returns:
        Path to the log directory.
    """
    if log_dir is None:
        log_dir = str(
            Path(__file__).resolve().parent / "logs"
        )

    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    # Root logger
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)  # capture all, handlers filter

    # Clear existing handlers
    root.handlers.clear()

    # Formatter
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)-7s] %(name)-20s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    simple_formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    # Console handler
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(getattr(logging, console_level.upper()))
    console.setFormatter(simple_formatter)
    root.addHandler(console)

    # File handler with rotation (50 MB × 4 files = 200 MB max)
    file_handler = RotatingFileHandler(
        log_path / "app.log",
        maxBytes=50 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(getattr(logging, file_level.upper()))
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # Error-only file (25 MB × 2 files = 50 MB)
    error_handler = RotatingFileHandler(
        log_path / "error.log",
        maxBytes=25 * 1024 * 1024,
        backupCount=1,
        encoding="utf-8",
    )
    error_handler.setLevel(logging.ERROR)
    error_handler.setFormatter(formatter)
    root.addHandler(error_handler)

    # Ring buffer for web UI
    ring = RingBufferHandler()
    ring.setLevel(logging.DEBUG)
    ring.setFormatter(simple_formatter)
    root.addHandler(ring)

    # Set noisy third-party loggers to WARNING
    for noisy in (
        "urllib3", "chardet", "asyncio", "playwright",
        "aiohttp", "openpyxl",
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    return log_path
