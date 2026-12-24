from __future__ import annotations

import logging
import tomllib
from pathlib import Path

import pytest

from omnitrace_toolkit.core.config_manager import ConfigManager, dump_toml
from omnitrace_toolkit.core.logger import redact_secrets, setup_logging
from omnitrace_toolkit.core.theme_manager import COLOR_ROLES, Theme, ThemeError, ThemeManager


def test_builtin_themes_load():
    manager = ThemeManager(ConfigManager())
    names = manager.names()
    for expected in ("classic", "dark", "monochrome", "high_contrast"):
        assert expected in names
    for theme in manager.list_themes():
        for role in COLOR_ROLES:
            assert theme.hex(role).startswith("#") and len(theme.hex(role)) == 7
    assert manager.get("dark").display_name == "Dark"
    assert manager.get("high_contrast").display_name == "High Contrast"


def test_theme_styles_and_no_color():
    manager = ThemeManager(ConfigManager(), no_color=False)
    classic = manager.get("classic")
    assert "#3b82f6" in classic.style("primary")
    assert classic.style("primary", "bold").startswith("bold")
    manager.no_color = True
    no_color_theme = manager.get("classic")
    style = no_color_theme.style("primary", "bold")
    assert "#" not in style
    assert "bold" in style
    styles = no_color_theme.as_rich_styles()
    assert "primary" not in styles or styles["primary"] == ""
    assert all("#" not in value for value in styles.values())


def test_theme_switch_persists(tmp_path):
    config = ConfigManager()
    manager = ThemeManager(config)
    manager.set_active("dark")
    assert config.get("appearance.theme") == "dark"
    assert Path(config.user_path).exists()
    reloaded = ThemeManager(ConfigManager())
    assert reloaded.active_name == "dark"
    with pytest.raises(ThemeError):
        manager.set_active("does_not_exist")


def test_custom_theme_save_delete_and_validation(tmp_path):
    config = ConfigManager()
    manager = ThemeManager(config)
    theme = manager.create_custom_theme(
        "ocean_custom",
        "Ocean Custom",
        {"primary": "#00aaff", "accent": "#00ffcc"},
        base="dark",
        components={"panel_box": "heavy", "header": "bold"},
    )
    assert theme.name == "ocean_custom"
    assert theme.source == "user"
    assert theme.colors["primary"] == "#00aaff"
    assert theme.colors["success"] == manager.get("dark").hex("success")
    assert theme.components["panel_box"] == "heavy"
    reloaded = ThemeManager(ConfigManager())
    assert "ocean_custom" in reloaded.names()
    assert reloaded.get("ocean_custom").colors["accent"] == "#00ffcc"
    # Validate errors.
    with pytest.raises(ThemeError):
        manager.create_custom_theme("bad_name!", "Bad", {})
    with pytest.raises(ThemeError):
        manager.create_custom_theme("bad_color", "Bad", {"primary": "red"})
    with pytest.raises(ThemeError):
        manager.create_custom_theme("bad_role", "Bad", {"not_a_role": "#ffffff"})
    with pytest.raises(ThemeError):
        manager.create_custom_theme("bad_box", "Bad", {}, components={"panel_box": "invisible"})
    assert manager.delete_user_theme("ocean_custom") is True
    assert "ocean_custom" not in manager.names()
    assert manager.delete_user_theme("ocean_custom") is False
    assert manager.delete_user_theme("classic") is False  # built-ins cannot be removed


def test_config_layering_persist_and_reset(tmp_path):
    config = ConfigManager()
    assert config.get("extraction.ocr_enabled") is True
    assert config.get("ocr.language") == "eng"
    assert config.get("web.allow_private_addresses") is False
    config.set("extraction.ocr_enabled", False, persist=True)
    config.set("ocr.language", "deu", persist=True)
    assert config.get("extraction.ocr_enabled") is False
    user_data = tomllib.loads(Path(config.user_path).read_text(encoding="utf-8"))
    assert user_data["extraction"]["ocr_enabled"] is False
    assert user_data["ocr"]["language"] == "deu"
    # New manager loads persisted overrides on top of defaults.
    reloaded = ConfigManager()
    assert reloaded.get("extraction.ocr_enabled") is False
    assert reloaded.get("extraction.max_file_size_mb") == 512
    assert reloaded.get("ocr.language") == "deu"
    # Runtime overrides win over persisted settings.
    overridden = ConfigManager(overrides={"ocr": {"language": "fra"}})
    assert overridden.get("ocr.language") == "fra"
    assert overridden.get("extraction.ocr_enabled") is False
    reloaded.reset_user_settings()
    assert reloaded.get("extraction.ocr_enabled") is True
    assert reloaded.get("ocr.language") == "eng"
    assert not Path(config.user_path).exists()


def test_dump_toml_round_trip():
    data = {
        "version": 1,
        "appearance": {"theme": "dark", "no_color": False},
        "extraction": {"hash_algorithms": ["sha256", "md5"], "max_text_chars": 1000, "ratio": 1.5, "note": 'quote " and slash \\'},
        "workflows": {"custom_one": {"title": "Custom One", "steps": ["exif", "hash"], "categories": ["image"]}},
    }
    rendered = dump_toml(data)
    parsed = tomllib.loads(rendered)
    assert parsed == data


def test_redact_secrets():
    assert "supersecret" not in redact_secrets("password=supersecret token=abc123")
    assert "abc123" not in redact_secrets("Authorization: Bearer abc123")
    assert "secretpass" not in redact_secrets("https://user:secretpass@example.com/path")
    assert "hello world" in redact_secrets("hello world")


def test_logging_json_redacts(tmp_path):
    log_path = tmp_path / "omnitrace.log"
    logger = setup_logging(level="INFO", log_file=log_path)
    logger.info("api_key=SECRETVALUE test message")
    logger.handlers[0].flush()
    content = log_path.read_text(encoding="utf-8")
    assert "SECRETVALUE" not in content
    assert "test message" in content
    assert '"level": "INFO"' in content
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)
