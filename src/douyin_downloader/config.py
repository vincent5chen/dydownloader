"""
Configuration management — YAML file + environment variable overrides.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional

import yaml


# ── Nested config dataclasses ────────────────────────────────────────────────

@dataclass
class BrowserConfig:
    """Playwright browser settings."""
    engine: Literal["chromium", "firefox", "webkit"] = "chromium"
    headless: bool = True
    viewport_width: int = 1920
    viewport_height: int = 1080
    timeout_ms: int = 30000
    navigation_timeout_ms: int = 45000


@dataclass
class OutputConfig:
    """Excel output settings."""
    directory: str = ""   # empty = use platform default (~/Downloads or ~/Documents)
    excel_prefix: str = "douyin_videos"
    date_suffix: bool = True
    _default_dir: str = field(default="", init=False, repr=False)

    def __post_init__(self):
        if not self.directory:
            import platform
            system = platform.system()
            if system == "Darwin":
                self._default_dir = str(Path.home() / "Downloads" / "douyin-downloader")
            elif system == "Windows":
                self._default_dir = str(Path.home() / "Documents" / "douyin-downloader")
            else:
                self._default_dir = str(Path.home() / "Downloads" / "douyin-downloader")
            self.directory = self._default_dir


@dataclass
class DownloadConfig:
    """Video download settings."""
    enabled: bool = True
    directory: str = ""  # empty = use platform default
    concurrency: int = 3
    retries: int = 3
    retry_delay: float = 2.0
    timeout: int = 120
    skip_existing: bool = True
    file_name_template: str = "{author} - {title}"

    def __post_init__(self):
        if not self.directory:
            import platform
            system = platform.system()
            if system == "Darwin":
                self.directory = str(Path.home() / "Downloads" / "douyin-downloader" / "videos")
            elif system == "Windows":
                self.directory = str(Path.home() / "Documents" / "douyin-downloader" / "videos")
            else:
                self.directory = str(Path.home() / "Downloads" / "douyin-downloader" / "videos")


@dataclass
class RateLimitConfig:
    """Rate limiting settings (operations per second)."""
    page_navigation: float = 0.5
    page_navigation_burst: int = 3
    scroll: float = 1.0
    video_download: float = 2.0
    video_download_burst: int = 5
    human_delay_min: float = 2.0
    human_delay_max: float = 5.0
    video_detail_concurrency: int = 3  # max concurrent video detail page visits


@dataclass
class ExtractionConfig:
    """Video extraction settings."""
    max_videos_per_url: int = 0     # 0 = unlimited
    max_pages: int = 0              # 0 = unlimited
    include_author: bool = True
    pagination_mode: Literal["scroll", "cursor", "hybrid"] = "hybrid"
    # scroll: use browser scrolling to trigger API calls (existing behavior)
    # cursor: use direct API with max_cursor pagination (lighter, more reliable)
    # hybrid: scroll first, fall back to cursor if scroll stalls


@dataclass
class AntiBlockConfig:
    """Anti-blocking / evasion settings."""
    cookies_dir: str = "./cookies"
    warmup: bool = True
    warmup_delay: float = 3.0
    ua_rotation: Literal["session", "request"] = "session"
    stealth_mode: bool = True
    proxy_file: Optional[str] = None
    proxy_strategy: Literal["round_robin", "random", "sticky"] = "round_robin"
    proxy_cooldown: int = 600


@dataclass
class LoggingConfig:
    """Logging settings."""
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    format: Literal["rich", "text"] = "rich"
    file: Optional[str] = None


@dataclass
class AnalysisConfig:
    """Video content analysis settings."""
    enabled: bool = True
    ocr_enabled: bool = True
    asr_enabled: bool = True
    ocr_interval: float = 2.0       # seconds between frame captures
    ocr_max_frames: int = 120        # max frames to extract
    ocr_confidence: float = 0.15     # minimum OCR confidence (0-1, lower=more results)


@dataclass
class LimitsConfig:
    """Filter limits for videos."""
    max_file_size_mb: int = 500
    min_duration_sec: int = 0
    max_duration_sec: int = 0


# ── Top-level settings ──────────────────────────────────────────────────────

@dataclass
class Settings:
    """Master configuration combining all subsystems."""
    browser: BrowserConfig = field(default_factory=BrowserConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    download: DownloadConfig = field(default_factory=DownloadConfig)
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    extraction: ExtractionConfig = field(default_factory=ExtractionConfig)
    anti_block: AntiBlockConfig = field(default_factory=AntiBlockConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    limits: LimitsConfig = field(default_factory=LimitsConfig)
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)


# ── YAML loading with env-var overrides ─────────────────────────────────────

def _resolve_env_path(value: str) -> str:
    """Resolve environment variable references like ${DOUYIN_OUTPUT_DIR}."""
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        env_var = value[2:-1]
        return os.environ.get(env_var, value)
    return value


def _merge_env_overrides(data: dict, prefix: str = "DOUYIN_") -> dict:
    """
    Override config values from environment variables.

    Environment variable naming: DOUYIN_{SECTION}__{KEY}
    e.g. DOUYIN_DOWNLOAD__CONCURRENCY=5
    """
    for key, value in os.environ.items():
        if not key.startswith(prefix):
            continue

        # Remove prefix: DOUYIN_DOWNLOAD__CONCURRENCY → DOWNLOAD__CONCURRENCY
        remainder = key[len(prefix):].lower()

        # Split on __ (double underscore) for nesting
        parts = remainder.split("__")
        if len(parts) < 2:
            continue

        section = parts[0]
        field_name = parts[1]

        if section in data and isinstance(data[section], dict):
            # Convert value to appropriate type
            current = data[section].get(field_name)
            if isinstance(current, bool):
                data[section][field_name] = value.lower() in ("true", "1", "yes")
            elif isinstance(current, int):
                data[section][field_name] = int(value)
            elif isinstance(current, float):
                data[section][field_name] = float(value)
            else:
                data[section][field_name] = value

    return data


def _dict_to_config(data: dict, config_class: type):
    """Recursively convert a dictionary to a dataclass instance."""
    field_types = {}
    for f_name, f_def in config_class.__dataclass_fields__.items():
        field_types[f_name] = f_def.type

    kwargs = {}
    for key, value in data.items():
        if key not in field_types:
            continue
        expected_type = field_types[key]
        # Handle nested dataclass: dict → nested config class
        if isinstance(value, dict) and hasattr(expected_type, "__dataclass_fields__"):
            kwargs[key] = _dict_to_config(value, expected_type)
        else:
            # Resolve env var references
            if isinstance(value, str):
                value = _resolve_env_path(value)
            kwargs[key] = value

    return config_class(**kwargs)


def load_config(config_path: Optional[str] = None) -> Settings:
    """
    Load configuration from YAML file with environment variable overrides.

    Priority: CLI args > env vars > YAML file > defaults

    Args:
        config_path: Path to YAML config file. If None, uses defaults only.

    Returns:
        Settings object with all configuration.
    """
    # Start with defaults
    settings_dict: dict = {
        "browser": {},
        "output": {},
        "download": {},
        "rate_limit": {},
        "extraction": {},
        "anti_block": {},
        "logging": {},
        "limits": {},
        "analysis": {},
    }

    # Load YAML if provided
    if config_path and Path(config_path).exists():
        with open(config_path, "r", encoding="utf-8") as f:
            yaml_data = yaml.safe_load(f) or {}
        # Merge YAML sections into defaults
        for section in settings_dict:
            if section in yaml_data and isinstance(yaml_data[section], dict):
                settings_dict[section].update(yaml_data[section])

    # Override with environment variables
    settings_dict = _merge_env_overrides(settings_dict)

    # Build Settings object
    return _dict_to_config(settings_dict, Settings)


# ── Default config file generator ───────────────────────────────────────────

DEFAULT_CONFIG_YAML = """\
# Douyin Downloader — Default Configuration
# ------------------------------------------
# Environment variable overrides:
#   DOUYIN_DOWNLOAD__CONCURRENCY=5
#   DOUYIN_BROWSER__HEADLESS=false
#   DOUYIN_OUTPUT__DIRECTORY=/path/to/output
# etc.

browser:
  engine: firefox           # chromium | firefox | webkit
  headless: true
  viewport_width: 1920
  viewport_height: 1080
  timeout_ms: 30000
  navigation_timeout_ms: 15000

output:
  directory: ./output
  excel_prefix: douyin_videos
  date_suffix: true

download:
  enabled: true
  directory: ./videos
  concurrency: 3
  retries: 3
  retry_delay: 2.0
  timeout: 120
  skip_existing: true
  file_name_template: "{author} - {title}"

rate_limit:
  page_navigation: 0.5
  page_navigation_burst: 3
  scroll: 1.0
  video_download: 2.0
  video_download_burst: 5
  human_delay_min: 2.0
  human_delay_max: 5.0

extraction:
  max_videos_per_url: 0
  max_pages: 0
  include_author: true
  pagination_mode: hybrid    # scroll | cursor | hybrid

anti_block:
  cookies_dir: ./cookies
  warmup: true
  warmup_delay: 3.0
  ua_rotation: session
  stealth_mode: true
  proxy_file: null
  proxy_strategy: round_robin
  proxy_cooldown: 600

logging:
  level: INFO
  format: rich
  file: null

limits:
  max_file_size_mb: 500
  min_duration_sec: 0
  max_duration_sec: 0

analysis:
  enabled: true
  ocr_enabled: true
  asr_enabled: true
  ocr_interval: 2.0
  ocr_max_frames: 120
  ocr_confidence: 0.5
"""


def write_default_config(path: str = "config.yaml") -> Path:
    """Write the default config file to disk. Returns path."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(DEFAULT_CONFIG_YAML, encoding="utf-8")
    return p
