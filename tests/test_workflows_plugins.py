from __future__ import annotations

import json
from pathlib import Path

import pytest

from omnitrace_toolkit.core.engine import OmniTraceEngine
from omnitrace_toolkit.core.plugin_manager import PluginManager
from omnitrace_toolkit.core.workflow import WorkflowError, WorkflowManager, WorkflowRunner, parse_steps


def test_builtin_workflows_exist():
    manager = WorkflowManager()
    names = manager.names()
    for expected in ("image_full", "image_metadata", "image_ocr", "document_full", "spreadsheet_full", "audio_full", "audio_transcribe", "video_full", "video_frames", "archive_audit", "web_intel", "database_full", "forensic_triage", "full_intelligence"):
        assert expected in names
    wf = manager.get("image_full")
    assert wf.builtin is True
    assert "exif" in wf.steps and "gps" in wf.steps and "ocr" in wf.steps and "hash" in wf.steps
    assert wf.categories == ["image"]


def test_parse_steps_variants():
    assert parse_steps("Image -> EXIF -> GPS -> OCR -> Timestamp -> Hash -> JSON Report") == ["image", "exif", "gps", "ocr", "timestamp", "hash", "json_report"]
    assert parse_steps(["exif", "gps", "exif"]) == ["exif", "gps"]
    assert parse_steps("document, text, links | tables; hash") == ["document", "text", "links", "tables", "hash"]


def test_custom_workflow_crud_persists(tmp_path):
    path = tmp_path / "workflows.toml"
    manager = WorkflowManager(user_path=path)
    wf = manager.create("my_pipeline", "exif -> gps -> ocr -> hash -> json_report", title="My Pipeline", description="Custom test", categories=["image"], output_format="json")
    assert wf.steps == ["exif", "gps", "ocr", "hash", "json_report"]
    assert wf.builtin is False
    assert path.exists()
    reloaded = WorkflowManager(user_path=path)
    assert reloaded.exists("my_pipeline")
    got = reloaded.get("my_pipeline")
    assert got.title == "My Pipeline"
    assert got.categories == ["image"]
    assert reloaded.delete("my_pipeline") is True
    assert not reloaded.exists("my_pipeline")
    assert reloaded.delete("my_pipeline") is False


def test_workflow_validation_errors(tmp_path):
    manager = WorkflowManager(user_path=tmp_path / "workflows.toml")
    with pytest.raises(WorkflowError):
        manager.create("image_full", ["exif"])  # reserved built-in name
    with pytest.raises(WorkflowError):
        manager.create("Bad Name!", ["exif"])
    with pytest.raises(WorkflowError):
        manager.create("empty", [])
    with pytest.raises(WorkflowError):
        manager.create("badcat", ["exif"], categories=["not_a_category"])
    with pytest.raises(WorkflowError):
        manager.create("badfmt", ["exif"], output_format="pdf")
    with pytest.raises(WorkflowError):
        manager.delete("image_full")
    with pytest.raises(WorkflowError):
        manager.get("missing_workflow")


def test_workflow_runner_image_metadata(engine, examples_dir, tmp_path):
    config = engine.config
    runner = WorkflowRunner(config, engine)
    out = tmp_path / "reports"
    run = runner.run("image_metadata", examples_dir / "sample_image.jpg", output_dir=out, report_formats=["json", "txt"])
    assert run.success is True
    assert run.name == "image_metadata"
    assert run.result is not None
    assert run.result.workflow == "image_metadata"
    assert "ocr" not in [r.name for r in run.result.extractors]
    assert len(run.report_paths) == 2
    for path in run.report_paths:
        assert Path(path).exists()
    assert any(p.endswith(".json") for p in run.report_paths)
    steps = {s.step: s for s in run.steps_completed}
    assert steps["exif"].status == "ok"
    assert steps["gps"].status == "ok"
    assert steps["hash"].status == "ok"
    assert steps["report"].status == "ok"
    assert "exif" in steps["exif"].detail


def test_workflow_category_mismatch(engine, examples_dir, tmp_path):
    runner = WorkflowRunner(engine.config, engine)
    with pytest.raises(ValueError, match="targets image"):
        runner.run("image_full", examples_dir / "sample_document.pdf", output_dir=tmp_path / "out", report_formats=["json"])


def test_workflow_report_format_from_step(engine, examples_dir, tmp_path):
    runner = WorkflowRunner(engine.config, engine)
    assert WorkflowRunner.report_formats_for(runner.workflows.get("image_forensic")) == ["html"]
    run = runner.run("image_forensic", examples_dir / "sample_image.jpg", output_dir=tmp_path / "out", options={"ocr_enabled": False})
    assert run.report_paths and run.report_paths[0].endswith(".html")


def test_engine_custom_inline_workflow(engine, examples_dir):
    from omnitrace_toolkit.core.workflow import Workflow

    wf = Workflow(name="custom_inline", title="Inline", description="", steps=["exif", "gps", "hash"], categories=["image"])
    result = engine.analyze(examples_dir / "sample_image.jpg", workflow=wf)
    names = [r.name for r in result.extractors]
    assert names == ["exif", "gps", "sidecar_notes"]  # wildcard plugin always runs
    assert "properties" not in names and "ocr" not in names and "xmp" not in names
    assert result.hashes
    # Selected steps ["exif","gps","hash"] do not request timestamp analysis.
    assert result.timestamps == {}
    assert result.engine["timestamps_skipped"] is True


def test_engine_workflow_steps_hash_skipped(engine, examples_dir):
    from omnitrace_toolkit.core.workflow import Workflow

    wf = Workflow(name="no_hash", title="No hash", description="", steps=["exif", "timestamp"], categories=["image"])
    result = engine.analyze(examples_dir / "sample_image.jpg", workflow=wf)
    assert result.hashes == {}
    assert result.engine["hash_skipped"] is True
    assert result.timestamps
    assert "ocr" in result.engine["extractors_skipped_by_workflow"]


def test_full_intelligence_runs_plugins_and_all(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_plain.txt", workflow="full_intelligence")
    assert result.workflow == "full_intelligence"
    assert [r.name for r in result.extractors] == ["txt", "sidecar_notes"]
    assert result.hashes and result.timestamps


def test_plugin_discovery_and_sidecar(tmp_path, isolated_user_config):
    from omnitrace_toolkit.core.config_manager import ConfigManager

    config = ConfigManager()
    manager = PluginManager(config)
    plugins = {p["name"]: p for p in manager.list_plugins()}
    assert "sidecar_notes" in plugins
    assert plugins["sidecar_notes"]["loaded"] is True
    assert plugins["sidecar_notes"]["extractors"] == ["sidecar_notes"]
    assert plugins["sidecar_notes"]["enabled"] is True

    sample = tmp_path / "doc.txt"
    sample.write_text("base text", encoding="utf-8")
    sidecar = tmp_path / "doc.notes.txt"
    sidecar.write_text("Analyst note with https://example.org/ref and a@example.org", encoding="utf-8")
    engine = OmniTraceEngine(config, plugin_manager=manager)
    result = engine.analyze(sample, options={"ocr_enabled": False})
    section = result.sections["sidecar_notes"]
    assert section["found"] is True
    assert section["sidecar_path"] == str(sidecar.resolve())
    assert "Analyst note" in result.metadata["external_notes"]
    assert result.field_provenance["external_notes"] == "external"
    assert any(link["url"] == "https://example.org/ref" for link in result.links)
    assert result.text == "base text"  # primary text remains the document


def test_plugin_disable_enable_persists(tmp_path, isolated_user_config):
    from omnitrace_toolkit.core.config_manager import ConfigManager

    config = ConfigManager()
    manager = PluginManager(config)
    assert manager.set_enabled("sidecar_notes", False) is True
    infos = {p["name"]: p for p in manager.list_plugins()}
    assert infos["sidecar_notes"]["enabled"] is False
    assert infos["sidecar_notes"]["loaded"] is False
    assert manager.extractors_for("document", "txt") == []
    # New manager reads persisted disabled list.
    manager2 = PluginManager(ConfigManager())
    assert {p["name"]: p for p in manager2.list_plugins()}["sidecar_notes"]["enabled"] is False
    assert manager2.set_enabled("sidecar_notes", True) is True
    assert {p["name"]: p for p in manager2.list_plugins()}["sidecar_notes"]["loaded"] is True
    assert manager2.set_enabled("does_not_exist", True) is False


def test_plugin_errors_are_isolated(tmp_path):
    (tmp_path / "broken.py").write_text("raise RuntimeError('plugin exploded at import')\n", encoding="utf-8")
    (tmp_path / "invalid.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "good.py").write_text(
        """
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
PLUGIN = {"name": "good_plugin", "version": "0.1", "description": "Good test plugin"}
class GoodExtractor(BaseExtractor):
    name = "good_extractor"
    category = "document"
    steps = ("good",)
    def extract(self, context: ExtractionContext) -> ModuleResult:
        return self._result(data={"ok": True}, metadata={"good_plugin_ran": True})
def get_extractors():
    return [GoodExtractor]
""",
        encoding="utf-8",
    )
    manager = PluginManager(directories=[tmp_path])
    plugins = {p["name"]: p for p in manager.list_plugins()}
    assert plugins["good_plugin"]["loaded"] is True
    assert plugins["good_plugin"]["extractors"] == ["good_extractor"]
    assert plugins["broken"]["loaded"] is False and "exploded" in plugins["broken"]["error"]
    assert plugins["invalid"]["loaded"] is False and "get_extractors" in plugins["invalid"]["error"]
    extractors = manager.extractors_for("document", "txt")
    assert [e.name for e in extractors] == ["good_extractor"]


def test_plugin_template_can_be_loaded(tmp_path):
    manager = PluginManager(directories=[tmp_path / "plugins"])
    path = manager.write_template("my_plugin.py")
    assert path.exists()
    assert "BaseExtractor" in path.read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        manager.write_template("my_plugin.py")
    loaded = PluginManager(directories=[tmp_path / "plugins"])
    infos = loaded.list_plugins()
    assert len(infos) == 1
    assert infos[0]["loaded"] is True
    assert infos[0]["extractors"] == ["example"]


def test_plugin_name_conflict_skipped(engine, tmp_path, monkeypatch):
    # A plugin trying to replace built-in "exif" must not shadow it.
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    (plugins_dir / "conflict.py").write_text(
        """
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
class FakeExif(BaseExtractor):
    name = "exif"
    category = "image"
    steps = ("exif",)
    def extract(self, context: ExtractionContext) -> ModuleResult:
        return self._result(data={"fake": True})
def get_extractors():
    return [FakeExif]
""",
        encoding="utf-8",
    )
    manager = PluginManager(engine.config, directories=[plugins_dir])
    engine.plugin_manager = manager
    from omnitrace_toolkit.core.dispatcher import Dispatcher

    engine.dispatcher = Dispatcher(engine.config, manager)
    from omnitrace_toolkit.core.models import FileTypeInfo

    decision = engine.dispatcher.route(FileTypeInfo(kind="jpeg", category="image"))
    assert "exif" in decision.names()
    assert any("conflicts with a built-in" in note for note in decision.notes)
    assert decision.names().count("exif") == 1
