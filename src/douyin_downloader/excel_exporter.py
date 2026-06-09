"""
Excel (.xlsx) export for Douyin video metadata.

.. deprecated::
    Web 端已移除 Excel 导出功能，数据仅保存到 MySQL。
    此模块仅保留供 CLI 模式使用，计划在未来版本移除。
"""

import logging
import warnings

warnings.warn(
    "excel_exporter is deprecated. Data is now stored in MySQL only.",
    DeprecationWarning,
    stacklevel=2,
)

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, numbers
from openpyxl.utils import get_column_letter

from .models import VideoInfo

logger = logging.getLogger(__name__)

# ── Column definitions ──────────────────────────────────────────────────────

COLUMNS = [
    ("视频ID", "video_id", 20),
    ("标题", "title", 50),
    ("链接", "url", 40),
    ("封面图", "cover_url", 50),
    ("标签", "tags_str", 30),
    ("点赞数", "like_count", 12),
    ("评论数", "comment_count", 12),
    ("收藏数", "collect_count", 12),
    ("分享数", "share_count", 12),
    ("播放量", "view_count", 12),
    ("时长(秒)", "duration_seconds", 12),
    ("作者昵称", "author_nickname", 20),
    ("作者ID", "author_id", 25),
    ("粉丝数", "author_followers", 12),
    ("音乐", "music_title", 30),
    ("发布时间", "create_time_str", 20),
    ("本地文件", "local_path", 50),
]

# Header style
HEADER_FILL = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
HEADER_FONT = Font(name="Microsoft YaHei", size=11, bold=True, color="FFFFFF")
CELL_FONT = Font(name="Microsoft YaHei", size=10)
NUMBER_FMT = '#,##0'


class ExcelExporter:
    """
    Accumulates video data and writes to an Excel file on flush().

    Usage:
        exporter = ExcelExporter(output_path)
        for video in videos:
            exporter.add_video(video)
        exporter.flush()
    """

    def __init__(self, output_path: Path):
        self._output_path = output_path
        self._videos: list[VideoInfo] = []
        self._wb: Optional[Workbook] = None

    def add_video(self, video: VideoInfo):
        """Add a VideoInfo to the export buffer."""
        self._videos.append(video)

    @property
    def video_count(self) -> int:
        """Number of videos accumulated."""
        return len(self._videos)

    def flush(self):
        """
        Write all accumulated videos to the Excel file.

        Creates the file if it doesn't exist, overwrites if it does.
        """
        if not self._videos:
            logger.warning("No videos to export.")
            return

        self._output_path.parent.mkdir(parents=True, exist_ok=True)
        wb = Workbook()
        ws = wb.active
        ws.title = "抖音视频"

        # ── Write headers ───────────────────────────────────────────────
        for col_idx, (col_name, _, _) in enumerate(COLUMNS, start=1):
            cell = ws.cell(row=1, column=col_idx, value=col_name)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = Alignment(horizontal="center", vertical="center")

        # ── Write data rows ─────────────────────────────────────────────
        for row_idx, video in enumerate(self._videos, start=2):
            row_data = self._video_to_row(video)
            for col_idx, value in enumerate(row_data, start=1):
                cell = ws.cell(row=row_idx, column=col_idx, value=value)
                cell.font = CELL_FONT
                cell.alignment = Alignment(vertical="center")

                # Number formatting
                col_name = COLUMNS[col_idx - 1][1]
                if col_name in (
                    "like_count", "comment_count", "collect_count",
                    "share_count", "view_count", "author_followers",
                ):
                    cell.number_format = NUMBER_FMT

        # ── Set column widths ───────────────────────────────────────────
        for col_idx, (_, _, width) in enumerate(COLUMNS, start=1):
            ws.column_dimensions[get_column_letter(col_idx)].width = width

        # ── Freeze header row ───────────────────────────────────────────
        ws.freeze_panes = "A2"

        # ── Auto-filter ─────────────────────────────────────────────────
        ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{len(self._videos) + 1}"

        # ── Save ────────────────────────────────────────────────────────
        wb.save(self._output_path)
        logger.info(f"Exported {len(self._videos)} videos to {self._output_path}")

    @staticmethod
    def _video_to_row(video: VideoInfo) -> list:
        """Convert a VideoInfo to a list of cell values for Excel."""
        # Format tags as comma-separated
        tags_str = ", ".join(video.tags) if video.tags else ""

        # Format create time
        if video.create_time:
            create_dt = datetime.fromtimestamp(video.create_time, tz=timezone.utc)
            # Convert to Asia/Shanghai (UTC+8)
            from datetime import timedelta
            create_dt = create_dt + timedelta(hours=8)
            create_time_str = create_dt.strftime("%Y-%m-%d %H:%M:%S")
        else:
            create_time_str = ""

        return [
            video.video_id,
            video.title,
            video.url,
            video.cover_url,
            tags_str,
            video.like_count,
            video.comment_count,
            video.collect_count,
            video.share_count,
            video.view_count,
            round(video.duration_seconds, 1),
            video.author.nickname if video.author else "",
            video.author.user_id if video.author else "",
            video.author.follower_count if video.author else 0,
            video.music_title or "",
            create_time_str,
            str(video.local_path) if video.local_path else "",
        ]
