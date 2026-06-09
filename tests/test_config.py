"""
Tests for configuration management (config.py).
"""

import os
import tempfile
from pathlib import Path

import pytest
import yaml

from douyin_downloader.config import (
    Settings,
    load_config,
    write_default_config,
)


class TestSettingsDefaults:
    """Default settings values."""

    def test_default_settings_creates(self):
        s = Settings()
        assert s.browser is not None
        assert s.output is not None
        assert s.download is not None
        assert s.rate_limit is not None
        assert s.extraction is not None
        assert s.anti_block is not None
        assert s.logging is not None
        assert s.limits is not None
        assert s.analysis is not None

    def test_browser_defaults(self):
        s = Settings()
        assert s.browser.engine == "chromium"
        assert s.browser.headless is True
        assert s.browser.timeout_ms == 30000

    def test_download_defaults(self):
        s = Settings()
        assert s.download.enabled is True
        assert s.download.concurrency == 3
        assert s.download.retries == 3

    def test_rate_limit_defaults(self):
        s = Settings()
        assert s.rate_limit.page_navigation == 0.5
        assert s.rate_limit.human_delay_min == 2.0
        assert s.rate_limit.human_delay_max == 5.0

    def test_extraction_defaults(self):
        s = Settings()
        assert s.extraction.max_videos_per_url == 0  # unlimited
        assert s.extraction.pagination_mode == "hybrid"

    def test_limits_defaults(self):
        s = Settings()
        assert s.limits.max_file_size_mb == 500

    def test_analysis_defaults(self):
        s = Settings()
        assert s.analysis.enabled is True
        assert s.analysis.ocr_enabled is True
        assert s.analysis.asr_enabled is True


class TestEnvVarOverrides:
    """Environment variable configuration overrides."""

    def test_override_concurrency(self):
        os.environ["DOUYIN_DOWNLOAD__CONCURRENCY"] = "8"
        settings_dict = {
            "download": {"concurrency": 3},
        }
        from douyin_downloader.config import _merge_env_overrides
        result = _merge_env_overrides(settings_dict)
        assert result["download"]["concurrency"] == 8

    def test_override_headless_bool(self):
        os.environ["DOUYIN_BROWSER__HEADLESS"] = "false"
        settings_dict = {
            "browser": {"headless": True},
        }
        from douyin_downloader.config import _merge_env_overrides
        result = _merge_env_overrides(settings_dict)
        assert result["browser"]["headless"] is False

    def test_override_headless_true_str(self):
        os.environ["DOUYIN_BROWSER__HEADLESS"] = "true"
        settings_dict = {
            "browser": {"headless": False},
        }
        from douyin_downloader.config import _merge_env_overrides
        result = _merge_env_overrides(settings_dict)
        assert result["browser"]["headless"] is True

    def test_override_timeout_int(self):
        os.environ["DOUYIN_BROWSER__TIMEOUT_MS"] = "60000"
        settings_dict = {
            "browser": {"timeout_ms": 30000},
        }
        from douyin_downloader.config import _merge_env_overrides
        result = _merge_env_overrides(settings_dict)
        assert result["browser"]["timeout_ms"] == 60000

    def test_override_float(self):
        os.environ["DOUYIN_RATE_LIMIT__PAGE_NAVIGATION"] = "1.5"
        settings_dict = {
            "rate_limit": {"page_navigation": 0.5},
        }
        from douyin_downloader.config import _merge_env_overrides
        result = _merge_env_overrides(settings_dict)
        assert result["rate_limit"]["page_navigation"] == 1.5

    def test_ignore_unknown_prefix(self):
        os.environ["OTHER_VAR"] = "value"
        settings_dict = {"download": {"concurrency": 3}}
        from douyin_downloader.config import _merge_env_overrides
        result = _merge_env_overrides(settings_dict)
        assert result["download"]["concurrency"] == 3


class TestYamlLoading:
    """YAML config file loading."""

    def test_load_from_yaml(self):
        yaml_content = """
download:
  concurrency: 5
  retries: 2
browser:
  headless: false
"""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            f.write(yaml_content)
            tmp_path = f.name

        try:
            settings = load_config(tmp_path)
            assert settings.download.concurrency == 5
            assert settings.download.retries == 2
            assert settings.browser.headless is False
        finally:
            os.unlink(tmp_path)

    def test_yaml_partial_override(self):
        """Only specified keys are overridden, rest use defaults."""
        yaml_content = """
download:
  concurrency: 10
"""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            f.write(yaml_content)
            tmp_path = f.name

        try:
            settings = load_config(tmp_path)
            assert settings.download.concurrency == 10
            # Defaults still apply for other sections
            assert settings.browser.headless is True
        finally:
            os.unlink(tmp_path)

    def test_empty_yaml_uses_defaults(self):
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            f.write("")
            tmp_path = f.name

        try:
            settings = load_config(tmp_path)
            assert settings.download.concurrency == 3
        finally:
            os.unlink(tmp_path)

    def test_nonexistent_file(self):
        """Loading from nonexistent path returns defaults."""
        settings = load_config("/nonexistent/path/config.yaml")
        assert settings.download.concurrency == 3


class TestWriteDefaultConfig:
    """Default config file generation."""

    def test_writes_file(self, temp_dir):
        config_path = temp_dir / "config.yaml"
        result = write_default_config(str(config_path))
        assert result.exists()
        assert config_path.exists()

    def test_contains_key_sections(self, temp_dir):
        config_path = temp_dir / "config.yaml"
        write_default_config(str(config_path))
        content = config_path.read_text(encoding="utf-8")
        assert "browser:" in content
        assert "download:" in content
        assert "rate_limit:" in content
        assert "extraction:" in content
        assert "anti_block:" in content
        assert "logging:" in content
        assert "limits:" in content
        assert "analysis:" in content


class TestDictToConfig:
    """Dictionary to dataclass conversion."""

    def test_nested_conversion(self):
        from douyin_downloader.config import (
            BrowserConfig,
            _dict_to_config,
        )
        data = {
            "engine": "firefox",
            "headless": False,
            "viewport_width": 1280,
            "viewport_height": 720,
            "timeout_ms": 15000,
            "navigation_timeout_ms": 10000,
        }
        result = _dict_to_config(data, BrowserConfig)
        assert isinstance(result, BrowserConfig)
        assert result.engine == "firefox"
        assert result.headless is False
        assert result.viewport_width == 1280
