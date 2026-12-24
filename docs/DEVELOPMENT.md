# Development Guide

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
python -m pip install -e .
python -m pytest
omnitrace-toolkit --version
```

## Regenerate sample files

```bash
python scripts/generate_examples.py --force
```

The generator creates synthetic images (with EXIF/GPS/XMP/IPTC/visible text), PDF (metadata, headings, link, table, attachment, 2 pages), DOCX, PPTX, XLSX (formulas + hidden sheet), ODS, MP3, MP4, SRT, ZIP/TAR.GZ, HTML, Markdown, TXT, CSV, JSON, JSONL, XML, and SQLite. It uses only local libraries; no network is required.

## Code layout

- `omnitrace_toolkit/core/`: orchestration, models, config, themes, logging, workflow, plugins
- `omnitrace_toolkit/extractors/`: extractor implementations grouped by category
- `omnitrace_toolkit/tools/`: hashing, duplicates, timestamps, location parsing, batch, comparison
- `omnitrace_toolkit/reports/`: JSON/CSV/TXT/HTML renderers and generator
- `omnitrace_toolkit/ui/`: Rich display, Typer CLI, interactive app, 18 section modules
- `tests/`: pytest suite

## Adding an extractor

1. Create `omnitrace_toolkit/extractors/<category>/<name>.py`.
2. Subclass `BaseExtractor`:

```python
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult

class ExampleExtractor(BaseExtractor):
    name = "example"
    display_name = "Example"
    version = "1.0.0"
    category = "document"          # image/document/spreadsheet/audio/video/archive/web/database
    provenance = "embedded"        # embedded/filesystem/computed/ocr/external/inferred
    description = "What it extracts."
    steps = ("example", "metadata")  # workflow step names

    def availability(self) -> tuple[bool, str]:
        # optional override for binary/API checks
        return True, "ready"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result()
        result.data = {"full": "structured section"}
        result.metadata = {"normalized_field": "value"}
        result.text = ""
        result.tables = []
        result.links = []
        return result
```

3. Route it in `omnitrace_toolkit/core/dispatcher.py` (`_builtin_for` and optionally `catalog()`).
4. Add a workflow if it should be opt-in or part of a built-in pipeline (`omnitrace_toolkit/core/workflow.py`).
5. Add tests in `tests/`.
6. Run `python -m pytest` and `python -m compileall -q core extractors tools reports ui`.

### Rules

- Never modify the source file.
- Never fabricate metadata; report missing fields and warnings.
- Set `provenance` accurately.
- Keep results JSON-serialisable (`json_safe`).
- Bound loops, rows, pages, sizes, and decompression to avoid runaway memory.
- Isolate optional dependency failures using `DependencyUnavailable`.
- Escape or pass untrusted text as `Text`/escaped markup in Rich output.

## Adding a plugin

See [`PLUGINS.md`](PLUGINS.md). Plugins can be developed in `omnitrace_toolkit/plugins/` (bundled) or `~/.config/omnitrace/plugins/` (user) and reloaded from the UI/CLI without editing core files.

## Adding a workflow

Add an entry to `BUILTIN_WORKFLOWS` in `omnitrace_toolkit/core/workflow.py`, or create a custom workflow from the CLI/UI. See [`WORKFLOWS.md`](WORKFLOWS.md).

## Adding a theme

Add `omnitrace_toolkit/themes/<name>.toml` with `name`, `display_name`, `description`, `[colors]`, and `[components]`. Required color roles: `primary`, `secondary`, `accent`, `success`, `warning`, `error`, `muted`, `text`, `surface`, `border`. Hex values must be `#RRGGBB`. Panel box values: `rounded`, `square`, `heavy`, `double`, `minimal`, `ascii`, `none`.

## Testing conventions

- Tests use `tmp_path` and an autouse fixture that redirects `OMNITRACE_CONFIG_DIR`, so the real user config is never touched.
- Session fixture `examples_dir` generates sample files if missing.
- CLI tests use Typer's `CliRunner` with `--no-color`; interactive tests use subprocess with piped input.
- Keep tests deterministic: avoid live internet, fixed ports, and wall-clock assumptions.
- External-tool tests should skip or branch based on availability where relevant.

Run targeted tests:

```bash
python -m pytest tests/test_archives.py -v
python -m pytest -k "pdf or docx" -v
```

## Style

- Python 3.11+ type hints (`from __future__ import annotations`).
- Standard library logging through `core.logger`; never log secrets or raw metadata.
- Keep modules focused; no single massive file.
- Prefer explicit error messages that tell the user which dependency/tool is missing.
- Preserve existing structure and naming conventions.

## Manual verification checklist

```bash
python main.py --version
python main.py --help
python main.py doctor
python main.py --no-color scan examples/sample_image.jpg --format json,html --output /tmp/ot_reports
python main.py --no-color batch examples --no-ocr --format json --output /tmp/ot_batch
python main.py --no-color extract-archive examples/sample_archive.zip --output /tmp/ot_extracted --yes
python main.py --no-color workflow list
python main.py --no-color plugins list
python main.py --no-color themes
python main.py --no-color compare examples/sample_data.json examples/sample_data.xml
python main.py --no-color hash examples/sample_plain.txt
printf '0\n' | python main.py --no-color
```
