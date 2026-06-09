"""
WebSocket connection pool manager.

Tracks active WebSocket connections per task and provides
methods to broadcast progress updates to connected clients.
"""

import json
import logging
from typing import Optional

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class WebSocketManager:
    """
    Manages WebSocket connections keyed by task_id.

    Multiple clients can connect to watch the same task.
    """

    def __init__(self):
        # task_id → set of WebSocket connections
        self._connections: dict[str, set[WebSocket]] = {}

    async def connect(self, task_id: str, websocket: WebSocket):
        """Accept and register a new WebSocket connection."""
        await websocket.accept()
        if task_id not in self._connections:
            self._connections[task_id] = set()
        self._connections[task_id].add(websocket)
        logger.debug(f"WebSocket connected for task {task_id} "
                      f"(total: {len(self._connections[task_id])})")

    def disconnect(self, task_id: str, websocket: WebSocket):
        """Remove a disconnected WebSocket."""
        if task_id in self._connections:
            self._connections[task_id].discard(websocket)
            if not self._connections[task_id]:
                del self._connections[task_id]
            logger.debug(f"WebSocket disconnected for task {task_id}")

    async def broadcast(self, task_id: str, message: dict):
        """
        Send a JSON message to all clients watching a task.

        Args:
            task_id: The task to broadcast to.
            message: A JSON-serializable dict.
        """
        if task_id not in self._connections:
            return

        dead: list[WebSocket] = []
        payload = json.dumps(message, ensure_ascii=False)

        for ws in self._connections[task_id]:
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)

        # Clean up dead connections
        for ws in dead:
            self.disconnect(task_id, ws)

    async def send_log(self, task_id: str, message: str, level: str = "info"):
        """Send a log message to task watchers."""
        await self.broadcast(task_id, {
            "type": "log",
            "message": message,
            "level": level,
        })

    async def send_video_found(self, task_id: str, video_data: dict):
        """Notify clients that a new video was found."""
        await self.broadcast(task_id, {
            "type": "video_found",
            "video": video_data,
        })

    async def send_download_progress(
        self, task_id: str, video_id: str, status: str
    ):
        """Notify clients about a video download status change."""
        await self.broadcast(task_id, {
            "type": "download_progress",
            "video_id": video_id,
            "status": status,
        })

    async def send_task_completed(self, task_id: str, stats: dict):
        """Notify clients that the task completed successfully."""
        await self.broadcast(task_id, {
            "type": "task_completed",
            "stats": stats,
        })

    async def send_task_failed(self, task_id: str, error: str):
        """Notify clients that the task failed."""
        await self.broadcast(task_id, {
            "type": "task_failed",
            "error": error,
        })

    async def send_task_started(self, task_id: str, page_type: str, url: str):
        """Notify clients that the task has started."""
        await self.broadcast(task_id, {
            "type": "task_started",
            "task_id": task_id,
            "page_type": page_type,
            "url": url,
        })

    @property
    def active_connections(self) -> int:
        """Total number of active WebSocket connections."""
        return sum(len(conns) for conns in self._connections.values())
