"""
Tests for video_analyzer.py — AnalysisResult model and helper functions.

Tests that don't require ffmpeg/easyocr/whisper (pure logic tests).
"""

import pytest

from douyin_downloader.video_analyzer import (
    AnalysisResult,
    VideoAnalyzer,
    _get_video_duration,
)


class TestAnalysisResult:
    """AnalysisResult data model."""

    def test_empty_result(self):
        r = AnalysisResult()
        assert r.video_path == ""
        assert r.ocr_text == ""
        assert r.asr_text == ""
        assert r.has_content is False
        assert r.error == ""

    def test_with_ocr_content(self):
        r = AnalysisResult()
        r.ocr_text = "画面中的文字"
        assert r.has_content is True

    def test_with_asr_content(self):
        r = AnalysisResult()
        r.asr_text = "语音转录的内容"
        assert r.has_content is True

    def test_with_both(self):
        r = AnalysisResult()
        r.ocr_text = "文字"
        r.asr_text = "语音"
        assert r.has_content is True

    def test_combined_text(self):
        r = AnalysisResult()
        r.ocr_text = "画面文字"
        r.asr_text = "语音内容"
        combined = r.combined_text
        assert "[画面文字]" in combined
        assert "画面文字" in combined
        assert "[语音内容]" in combined
        assert "语音内容" in combined

    def test_combined_text_ocr_only(self):
        r = AnalysisResult()
        r.ocr_text = "文字"
        combined = r.combined_text
        assert "[画面文字]" in combined
        assert "[语音内容]" not in combined

    def test_combined_text_asr_only(self):
        r = AnalysisResult()
        r.asr_text = "语音"
        combined = r.combined_text
        assert "[语音内容]" in combined
        assert "[画面文字]" not in combined

    def test_combined_text_empty(self):
        r = AnalysisResult()
        assert r.combined_text == ""

    def test_has_error(self):
        r = AnalysisResult()
        r.ocr_error = "OCR失败"
        assert r.ocr_error == "OCR失败"

    def test_to_dict(self):
        r = AnalysisResult(video_path="/path/video.mp4")
        r.ocr_text = "文字"
        r.asr_text = "语音"
        d = r.to_dict()
        assert d["video_path"] == "/path/video.mp4"
        assert d["ocr_text"] == "文字"
        assert d["has_content"] is True


class TestVideoAnalyzerInit:
    """VideoAnalyzer configuration."""

    def test_default_init(self):
        a = VideoAnalyzer()
        assert a.ocr_enabled is True
        assert a.asr_enabled is True
        assert a.ocr_interval == 2.0
        assert a.ocr_max_frames == 120
        assert a.on_progress is None

    def test_disabled_modes(self):
        a = VideoAnalyzer(ocr_enabled=False, asr_enabled=False)
        assert a.ocr_enabled is False
        assert a.asr_enabled is False

    def test_custom_interval(self):
        a = VideoAnalyzer(ocr_interval=3.0, ocr_max_frames=60)
        assert a.ocr_interval == 3.0
        assert a.ocr_max_frames == 60

    def test_progress_callback(self):
        calls = []
        def cb(stage, msg, progress):
            calls.append((stage, progress))
        a = VideoAnalyzer(on_progress=cb)
        a._progress("test", "testing", 0.5)
        assert len(calls) == 1
        assert calls[0] == ("test", 0.5)

    def test_progress_callback_clamped(self):
        calls = []
        def cb(stage, msg, progress):
            calls.append(progress)
        a = VideoAnalyzer(on_progress=cb)
        a._progress("x", "y", 1.5)  # Should be clamped to 1.0
        assert calls[0] == 1.0

    def test_progress_no_callback(self):
        a = VideoAnalyzer()
        # Should not raise
        a._progress("test", "msg", 0.5)

    def test_analyze_nonexistent_file(self, temp_dir):
        a = VideoAnalyzer()
        result = a.analyze(temp_dir / "nonexistent.mp4")
        assert result.error != ""
        assert "not found" in result.error.lower()
