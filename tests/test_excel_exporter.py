"""
Tests for Excel export (excel_exporter.py).
"""

import tempfile
from pathlib import Path

import pytest
from openpyxl import load_workbook

from douyin_downloader.config import Settings
from douyin_downloader.excel_exporter import COLUMNS, ExcelExporter


class TestExcelExporter:
    """Excel export tests."""

    def test_empty_flush_no_error(self, temp_dir):
        """Exporting with no videos should not crash."""
        excel_path = temp_dir / "empty.xlsx"
        exporter = ExcelExporter(excel_path)
        # flush with no videos — should warn but not error
        exporter.flush()
        # File should not be created for empty export
        assert not excel_path.exists()

    def test_single_video_export(self, temp_dir, sample_video_info):
        excel_path = temp_dir / "single.xlsx"
        exporter = ExcelExporter(excel_path)
        exporter.add_video(sample_video_info)
        assert exporter.video_count == 1
        exporter.flush()

        assert excel_path.exists()
        wb = load_workbook(excel_path)
        ws = wb.active
        assert ws.title == "抖音视频"
        # Header row + 1 data row
        assert ws.max_row == 2
        # Check header
        assert ws.cell(1, 1).value == "视频ID"
        # Check data
        assert ws.cell(2, 1).value == "7433177272075078975"

    def test_multi_video_export(self, temp_dir, sample_video_info):
        excel_path = temp_dir / "multi.xlsx"
        exporter = ExcelExporter(excel_path)

        # Add 5 videos (copy with different IDs)
        for i in range(5):
            v = sample_video_info
            v.video_id = str(int(sample_video_info.video_id) + i)
            exporter.add_video(v)

        assert exporter.video_count == 5
        exporter.flush()

        wb = load_workbook(excel_path)
        ws = wb.active
        assert ws.max_row == 6  # header + 5 rows

    def test_column_headers(self, temp_dir, sample_video_info):
        excel_path = temp_dir / "headers.xlsx"
        exporter = ExcelExporter(excel_path)
        exporter.add_video(sample_video_info)
        exporter.flush()

        wb = load_workbook(excel_path)
        ws = wb.active

        expected_headers = [col[0] for col in COLUMNS]
        for i, expected in enumerate(expected_headers, start=1):
            assert ws.cell(1, i).value == expected, f"Column {i} mismatch"

    def test_tags_formatting(self, temp_dir):
        from douyin_downloader.models import VideoInfo
        excel_path = temp_dir / "tags.xlsx"
        exporter = ExcelExporter(excel_path)

        video = VideoInfo(
            video_id="1",
            title="测试",
            tags=["猫", "搞笑", "日常"],
        )
        exporter.add_video(video)
        exporter.flush()

        wb = load_workbook(excel_path)
        ws = wb.active
        # Tags column is the 5th column (index 5 in 1-based)
        _, _, _, _, col_idx = [
            (i, c[0], c[1], c[2], i)
            for i, c in enumerate(COLUMNS, start=1)
            if c[1] == "tags_str"
        ][0]
        assert "猫, 搞笑, 日常" == ws.cell(2, col_idx).value

    def test_like_count_numeric(self, temp_dir, sample_video_info):
        excel_path = temp_dir / "numeric.xlsx"
        exporter = ExcelExporter(excel_path)
        exporter.add_video(sample_video_info)
        exporter.flush()

        wb = load_workbook(excel_path)
        ws = wb.active

        # Find like_count column
        for i, col_def in enumerate(COLUMNS, start=1):
            if col_def[1] == "like_count":
                assert ws.cell(2, i).value == 1000
                break

    def test_freeze_panes(self, temp_dir, sample_video_info):
        excel_path = temp_dir / "freeze.xlsx"
        exporter = ExcelExporter(excel_path)
        exporter.add_video(sample_video_info)
        exporter.flush()

        wb = load_workbook(excel_path)
        ws = wb.active
        assert ws.freeze_panes == "A2"

    def test_output_dir_created(self, temp_dir):
        excel_path = temp_dir / "subdir" / "test.xlsx"
        exporter = ExcelExporter(excel_path)

        from douyin_downloader.models import VideoInfo
        exporter.add_video(VideoInfo(video_id="1", title="test"))
        exporter.flush()

        assert excel_path.exists()
