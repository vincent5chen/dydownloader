"""
Background task management for the Douyin web app.

Composed from:
  - task_state.py       — TaskState dataclass
  - task_executor.py    — ExecutorMixin (task creation, running, downloading)
  - task_pagination.py  — PaginationMixin (page fetching, caching, sync)
"""

import asyncio
import logging
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from douyin_downloader.config import Settings
from douyin_downloader.session_manager import SessionManager

from web.task_executor import ExecutorMixin
from web.task_pagination import PaginationMixin
from web.task_state import TaskState  # noqa: F401 — re-exported for callers
from web.ws_manager import WebSocketManager

logger = logging.getLogger(__name__)


class TaskManager(ExecutorMixin, PaginationMixin):
    """Orchestrates background tasks: extraction, pagination, downloading."""

    def __init__(self, config: Settings, ws_manager: WebSocketManager):
        self._config = config
        self._ws = ws_manager
        self._tasks: dict[str, TaskState] = {}
        self._session: Optional[SessionManager] = None
        self._session_lock = asyncio.Lock()
        self._downloads_dir = Path(__file__).resolve().parent / "downloads"

    @property
    def downloads_dir(self) -> Path:
        return self._downloads_dir
