"""
Video content analyzer — OCR + Speech-to-Text.

Extracts copywriting from downloaded Douyin videos:
1. OCR: Recognizes text overlays in video frames (easyocr)
2. ASR: Transcribes speech audio to text (faster-whisper)

Results can be stored in the database for search/analysis.
"""

import asyncio
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# ── Progress callback type ───────────────────────────────────────────────

ProgressCallback = Callable[[str, str, float], None]
"""Callback signature: (stage: str, message: str, progress: float 0-1)"""


# ── Lazily loaded models (heavy, loaded once and cached) ────────────────

_ocr_reader = None
_asr_model = None


def _get_ocr_reader():
    """Lazy-load easyocr reader (Chinese + English)."""
    global _ocr_reader
    if _ocr_reader is None:
        import easyocr
        logger.info("Loading EasyOCR reader (ch_sim + en)...")
        _ocr_reader = easyocr.Reader(['ch_sim', 'en'], gpu=False)
        logger.info("EasyOCR reader loaded")
    return _ocr_reader


def _get_asr_model():
    """Lazy-load faster-whisper model (small, supports Chinese)."""
    global _asr_model
    if _asr_model is None:
        from faster_whisper import WhisperModel
        logger.info("Loading faster-whisper model (tiny)...")
        # tiny model is ~70MB, supports Chinese, fast on CPU
        _asr_model = WhisperModel(
            "tiny",
            device="cpu",
            compute_type="int8",  # int8 for CPU speed
        )
        logger.info("faster-whisper model loaded")
    return _asr_model


# ── Frame extraction ─────────────────────────────────────────────────────

def extract_frames(
    video_path: str | Path,
    output_dir: str | Path,
    interval: float = 1.5,
    max_frames: int = 150,
) -> list[Path]:
    """
    Extract frames from video at regular intervals using ffmpeg.

    Args:
        video_path: Path to the video file.
        output_dir: Directory to save extracted frames.
        interval: Seconds between frame captures.
        max_frames: Maximum number of frames to extract.

    Returns:
        List of paths to extracted frame images.
    """
    video_path = Path(video_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not video_path.exists():
        logger.error(f"Video file not found: {video_path}")
        return []

    # Get video duration
    duration = _get_video_duration(video_path)
    if duration <= 0:
        logger.warning(f"Cannot determine duration for {video_path}")
        return []

    # Calculate frame count
    num_frames = min(int(duration / interval), max_frames)
    if num_frames <= 0:
        num_frames = 1

    output_pattern = output_dir / "frame_%04d.jpg"

    cmd = [
        "ffmpeg",
        "-i", str(video_path),
        "-vf", f"fps=1/{interval}",
        "-vframes", str(num_frames),
        "-q:v", "3",  # good quality JPEG
        "-y",  # overwrite
        str(output_pattern),
    ]

    try:
        subprocess.run(
            cmd,
            capture_output=True,
            timeout=120,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        logger.error(f"ffmpeg frame extraction failed: {e.stderr.decode()[:200]}")
        return []
    except subprocess.TimeoutExpired:
        logger.error("ffmpeg frame extraction timed out")
        return []

    frames = sorted(output_dir.glob("frame_*.jpg"))
    logger.debug(f"Extracted {len(frames)} frames from {video_path.name}")
    return frames


def _get_video_duration(video_path: Path) -> float:
    """Get video duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return float(result.stdout.strip())
    except (ValueError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return 0.0


# ── Audio extraction ─────────────────────────────────────────────────────

def extract_audio(
    video_path: str | Path,
    output_path: str | Path,
) -> Optional[Path]:
    """
    Extract audio track from video as WAV (16kHz mono, required by whisper).

    Args:
        video_path: Path to the video file.
        output_path: Path to save the extracted audio (.wav).

    Returns:
        Path to the audio file, or None on failure.
    """
    video_path = Path(video_path)
    output_path = Path(output_path)

    cmd = [
        "ffmpeg",
        "-i", str(video_path),
        "-vn",  # no video
        "-acodec", "pcm_s16le",  # PCM 16-bit
        "-ar", "16000",  # 16kHz
        "-ac", "1",  # mono
        "-y",  # overwrite
        str(output_path),
    ]

    try:
        subprocess.run(cmd, capture_output=True, check=True, timeout=120)
        if output_path.exists() and output_path.stat().st_size > 0:
            logger.debug(f"Extracted audio: {output_path} ({output_path.stat().st_size} bytes)")
            return output_path
    except subprocess.CalledProcessError as e:
        logger.error(f"ffmpeg audio extraction failed: {e.stderr.decode()[:200]}")
    except subprocess.TimeoutExpired:
        logger.error("ffmpeg audio extraction timed out")

    return None


# ── OCR Analysis ─────────────────────────────────────────────────────────

def ocr_frames(
    frame_paths: list[Path],
    confidence_threshold: float = 0.15,
) -> str:
    if not frame_paths:
        return ""

    reader = _get_ocr_reader()
    all_texts: list[tuple[str, float]] = []

    for i, frame_path in enumerate(frame_paths):
        try:
            results = reader.readtext(str(frame_path))
            for item in results:
                try:
                    bbox, text, confidence = item
                    # Handle numpy compatibility: convert types explicitly
                    text = str(text).strip() if text else ""
                    confidence = float(confidence) if confidence is not None else 0.0
                    if text and confidence >= float(confidence_threshold):
                        all_texts.append((text, confidence))
                except (ValueError, TypeError) as e:
                    logger.debug("OCR parse error on frame %s: %s", frame_path.name, e)
        except Exception as e:
            logger.debug("OCR error on frame %s: %s", frame_path.name, e)

    if not all_texts:
        return ""

    seen: dict[str, float] = {}
    for text, conf in all_texts:
        key = re.sub(r'\s+', '', text.lower())
        if key not in seen or conf > seen[key]:
            seen[key] = text

    unique_texts = sorted(seen.values(), key=len, reverse=True)
    meaningful = [t for t in unique_texts if len(t) >= 2]

    result = "\n".join(meaningful)
    logger.info("OCR extracted %d unique text segments", len(meaningful))
    return result


# ── Speech-to-Text ────────────────────────────────────────────────────────

def transcribe_audio(
    audio_path: str | Path,
    language: str = "zh",
) -> str:
    """
    Transcribe audio to text using faster-whisper.

    Args:
        audio_path: Path to the audio file (.wav, 16kHz mono).
        language: Language code ('zh' for Chinese).

    Returns:
        Transcribed text, or empty string on failure.
    """
    audio_path = Path(audio_path)
    if not audio_path.exists() or audio_path.stat().st_size == 0:
        return ""

    model = _get_asr_model()

    try:
        segments, info = model.transcribe(
            str(audio_path),
            language=language,
            beam_size=5,
            vad_filter=True,  # filter out silence
        )

        texts: list[str] = []
        for segment in segments:
            text = segment.text.strip()
            if text:
                texts.append(text)

        result = " ".join(texts)
        logger.info(
            f"ASR transcribed {len(texts)} segments "
            f"(detected language: {info.language}, probability: {info.language_probability:.2f})"
        )
        return result

    except Exception as e:
        logger.error(f"Speech transcription failed: {e}")
        return ""


# ── Combined analysis ────────────────────────────────────────────────────

class VideoAnalyzer:
    """
    Analyze a downloaded Douyin video: OCR frame text + speech-to-text.

    Usage:
        analyzer = VideoAnalyzer()
        result = analyzer.analyze("/path/to/video.mp4")
        print(result.ocr_text)
        print(result.asr_text)

    With progress callback:
        def on_progress(stage, message, progress):
            print(f"[{stage}] {progress*100:.0f}% — {message}")
        analyzer = VideoAnalyzer(on_progress=on_progress)
        result = analyzer.analyze("/path/to/video.mp4")
    """

    def __init__(
        self,
        ocr_enabled: bool = True,
        asr_enabled: bool = True,
        ocr_interval: float = 2.0,
        ocr_max_frames: int = 120,
        on_progress: Optional[ProgressCallback] = None,
    ):
        self.ocr_enabled = ocr_enabled
        self.asr_enabled = asr_enabled
        self.ocr_interval = ocr_interval
        self.ocr_max_frames = ocr_max_frames
        self.on_progress = on_progress

    def _progress(self, stage: str, message: str, progress: float):
        """Emit a progress update if callback is set."""
        if self.on_progress:
            try:
                self.on_progress(stage, message, min(progress, 1.0))
            except Exception:
                pass  # Don't let callback errors break analysis

    def analyze(self, video_path: str | Path) -> "AnalysisResult":
        """
        Run full analysis on a video file.

        Args:
            video_path: Path to the downloaded video file.

        Returns:
            AnalysisResult with ocr_text and asr_text.
            Partial results are saved even if one analysis stage fails.
        """
        video_path = Path(video_path)
        result = AnalysisResult(video_path=str(video_path))

        if not video_path.exists():
            result.error = f"Video file not found: {video_path}"
            return result

        self._progress("init", f"开始分析: {video_path.name}", 0.0)

        # Create temp directory for intermediate files
        with tempfile.TemporaryDirectory(prefix="douyin_analyze_") as tmpdir:
            tmp = Path(tmpdir)

            # ── OCR ──────────────────────────────────────────────────────
            if self.ocr_enabled:
                try:
                    self._progress("ocr", "正在提取视频帧...", 0.05)
                    frames = extract_frames(
                        video_path,
                        tmp / "frames",
                        interval=self.ocr_interval,
                        max_frames=self.ocr_max_frames,
                    )
                    if frames:
                        total = len(frames)
                        self._progress(
                            "ocr", f"正在识别 {total} 帧文字...", 0.15
                        )
                        result.ocr_text = ocr_frames(frames)
                        self._progress(
                            "ocr",
                            f"OCR 完成: 识别到 {len(result.ocr_text.split(chr(10)))} 段文字",
                            0.45,
                        )
                    else:
                        self._progress("ocr", "未能提取视频帧", 0.45)
                        logger.warning(
                            f"No frames extracted from {video_path.name}"
                        )
                except Exception as e:
                    logger.error(f"OCR analysis failed: {e}")
                    result.ocr_error = str(e)
                    self._progress("ocr", f"OCR 失败: {e}", 0.45)
            else:
                self._progress("ocr", "OCR 已禁用，跳过", 0.45)

            # ── ASR ──────────────────────────────────────────────────────
            if self.asr_enabled:
                try:
                    self._progress("asr", "正在提取音频...", 0.50)
                    audio_path = tmp / "audio.wav"
                    extracted = extract_audio(video_path, audio_path)
                    if extracted:
                        size_mb = (
                            extracted.stat().st_size / 1024 / 1024
                        )
                        self._progress(
                            "asr",
                            f"正在语音转文字 (音频 {size_mb:.1f}MB)...",
                            0.60,
                        )
                        result.asr_text = transcribe_audio(extracted)
                        seg_count = (
                            len(result.asr_text.split())
                            if result.asr_text
                            else 0
                        )
                        self._progress(
                            "asr",
                            f"ASR 完成: 转录 {seg_count} 个词",
                            0.95,
                        )
                    else:
                        self._progress("asr", "未能提取音频", 0.95)
                        logger.warning(
                            f"No audio extracted from {video_path.name}"
                        )
                except Exception as e:
                    logger.error(f"ASR analysis failed: {e}")
                    result.asr_error = str(e)
                    self._progress("asr", f"ASR 失败: {e}", 0.95)
            else:
                self._progress("asr", "ASR 已禁用，跳过", 0.95)

            self._progress(
                "done",
                f"分析完成 (OCR: {'有' if result.ocr_text else '无'}内容, "
                f"ASR: {'有' if result.asr_text else '无'}内容)",
                1.0,
            )

        return result


class AnalysisResult:
    """Result of video content analysis."""

    def __init__(self, video_path: str = ""):
        self.video_path = video_path
        self.ocr_text: str = ""    # Text found in video frames
        self.asr_text: str = ""    # Speech transcribed to text
        self.ocr_error: str = ""
        self.asr_error: str = ""
        self.error: str = ""

    @property
    def combined_text(self) -> str:
        """Combined OCR + ASR text for search/indexing."""
        parts = []
        if self.ocr_text:
            parts.append(f"[画面文字]\n{self.ocr_text}")
        if self.asr_text:
            parts.append(f"[语音内容]\n{self.asr_text}")
        return "\n\n".join(parts)

    @property
    def has_content(self) -> bool:
        return bool(self.ocr_text or self.asr_text)

    def to_dict(self) -> dict:
        return {
            "video_path": self.video_path,
            "ocr_text": self.ocr_text,
            "asr_text": self.asr_text,
            "combined_text": self.combined_text,
            "ocr_error": self.ocr_error,
            "asr_error": self.asr_error,
            "error": self.error,
            "has_content": self.has_content,
        }


# ── Async wrapper for use in async contexts ───────────────────────────────

async def analyze_video_async(
    video_path: str | Path,
    ocr_enabled: bool = True,
    asr_enabled: bool = True,
    on_progress: Optional[ProgressCallback] = None,
) -> AnalysisResult:
    """
    Async wrapper: run video analysis in a thread pool.

    Use this in async code (e.g., task_manager) to avoid blocking the event loop.

    Args:
        video_path: Path to video file.
        ocr_enabled: Enable OCR frame text extraction.
        asr_enabled: Enable speech-to-text transcription.
        on_progress: Optional callback for progress updates.
            Signature: (stage: str, message: str, progress: float 0-1)
    """
    analyzer = VideoAnalyzer(
        ocr_enabled=ocr_enabled,
        asr_enabled=asr_enabled,
        on_progress=on_progress,
    )
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, analyzer.analyze, video_path)
