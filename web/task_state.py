"""
TaskState dataclass — shared state container for web tasks.
"""

import time
from dataclasses import dataclass, field


@dataclass
class TaskState:
    task_id: str
    url: str
    user_id: str = ""
    page_type: str = ""
    douyin_sec_uid: str = ""
    status: str = "pending"
    videos_found: int = 0
    video_list: list[dict] = field(default_factory=list)
    videos_downloaded: int = 0
    videos_failed: int = 0
    total_pages: int = 1
    error: str = ""
    created_at: float = 0.0
    finished_at: float = 0.0
    download_enabled: bool = True
    max_videos: int = 0
    download_dir: str = ""
    cursor: int = 0
    has_more: bool = False
    url_template: str = ""
    cursors: list = field(default_factory=list)
    loaded_pages: dict = field(default_factory=dict)
    source: str = "api"
    synced: bool = False
    total_videos_backend: int = 0
    sign_fn_name: str = ""
    page = None

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id, "url": self.url, "user_id": self.user_id,
            "page_type": self.page_type,
            "status": self.status, "videos_found": self.videos_found,
            "videos_downloaded": self.videos_downloaded,
            "videos_failed": self.videos_failed,
            "total_pages": self.total_pages, "video_list": self.video_list,
            "error": self.error, "download_enabled": self.download_enabled,
            "max_videos": self.max_videos,
            "download_dir": self.download_dir, "created_at": self.created_at,
            "finished_at": self.finished_at, "source": self.source,
            "synced": self.synced, "has_more": self.has_more,
            "total_videos_backend": self.total_videos_backend,
            "elapsed": ((self.finished_at or time.time()) - self.created_at),
        }
