"""Shared pytest fixtures for OmniTrace tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_user_config(tmp_path, monkeypatch):
    """Keep every test away from the real ~/.config/omnitrace directory."""
    config_dir = tmp_path / "user_config"
    monkeypatch.setenv("OMNITRACE_CONFIG_DIR", str(config_dir))
    yield config_dir


@pytest.fixture(scope="session")
def project_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def examples_dir(project_root: Path) -> Path:
    path = project_root / "examples"
    required = ["sample_image.jpg", "sample_document.pdf", "sample_document.docx", "sample_spreadsheet.xlsx", "sample_data.csv", "sample_page.html"]
    if not all((path / name).exists() for name in required):
        from scripts.generate_examples import generate

        generate(path, force=False)
    return path


@pytest.fixture()
def engine(isolated_user_config):
    from omnitrace_toolkit.core.config_manager import ConfigManager
    from omnitrace_toolkit.core.engine import OmniTraceEngine

    return OmniTraceEngine(ConfigManager())
