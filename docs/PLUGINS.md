# OmniTrace Plugins

Plugins let you add local extractors without modifying OmniTrace's core routing. They are ordinary Python modules loaded from:

1. `omnitrace_toolkit/plugins/` (bundled with the package)
2. `~/.config/omnitrace/plugins/` (or `$OMNITRACE_CONFIG_DIR/plugins`)

> **Trust warning:** plugins execute as normal Python code with your user permissions. Only install or run plugins you trust.

## Plugin contract

A plugin module must expose one of:

- `get_extractors()` returning a list of `BaseExtractor` subclasses or instances
- `EXTRACTORS` list of the same

Optional metadata dictionary:

```python
PLUGIN = {
    "name": "my_plugin",
    "version": "1.0.0",
    "author": "@explorefaith",
    "description": "Short description",
}
```

Each extractor must:

- subclass `extractors.base.BaseExtractor`
- have a non-empty `name`
- have a valid `category` from `image`, `document`, `spreadsheet`, `audio`, `video`, `archive`, `web`, `database`, `unknown`, or `any`
- optionally define `kinds = ("pdf", "docx")` to restrict routing to detected kinds
- implement `extract(context) -> ModuleResult`

## Minimal example

```python
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult


class MyExtractor(BaseExtractor):
    name = "my_extractor"
    display_name = "My Extractor"
    version = "1.0.0"
    category = "document"       # or "any"
    provenance = "external"     # embedded/filesystem/computed/ocr/external/inferred
    description = "What this extractor does."
    steps = ("my_step",)        # workflow steps that enable it; "*" = always run
    kinds = ()                  # optional tuple of detected kinds

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result()
        # context.path: read-only Path
        # context.file_type: FileTypeInfo
        # context.options: flat option dictionary
        # context.prior: dict of earlier ModuleResults (by extractor name)
        result.data = {"example": True}
        result.metadata = {"my_field": "value"}
        return result


def get_extractors():
    return [MyExtractor]
```

`BaseExtractor.run()` handles timing, availability checks, and error isolation. Raise `DependencyUnavailable("module", "feature")` when an optional dependency is missing; it becomes an `unavailable` report status with a clear message.

## Available context

| Attribute | Description |
|---|---|
| `context.path` | Resolved file path (read-only access recommended) |
| `context.file_type` | `FileTypeInfo` (kind, category, MIME, signature, extension match) |
| `context.options` | Flat merged config + runtime options |
| `context.output_dir` / `context.result_dir` | Optional user-selected output directory |
| `context.prior` | Prior `ModuleResult` objects keyed by extractor name |
| `context.max_text_chars`, `context.max_table_rows`, `context.ocr_enabled` | Convenience properties |

## Provenance

Set `provenance` to accurately describe the origin of `result.metadata`:

- `embedded` — original metadata in the file
- `external` — fetched content or analyst sidecar files
- `computed` — derived values
- `ocr` — recognized visible text
- `inferred` — AI/heuristic observations (must be clearly labelled)

## Enabling and disabling

```bash
omnitrace-toolkit plugins list
omnitrace-toolkit plugins disable sidecar_notes
omnitrace-toolkit plugins enable sidecar_notes
omnitrace-toolkit plugins reload
```

Disabled plugin names are stored in `plugins.disabled` in user settings. Disabled plugins are listed but not loaded into routing.

## Example: sidecar notes plugin

[`omnitrace_toolkit/plugins/sidecar_notes.py`](../omnitrace_toolkit/plugins/sidecar_notes.py) looks for:

```text
photo.jpg.notes.txt
photo.jpg.notes.md
photo.notes.txt
photo.notes.md
```

If present, it reads the sidecar (max 128 KiB), records SHA-256, text, entities and path under section `sidecar_notes`, and adds metadata `external_notes` with provenance `external`. The primary document text is not replaced. If no sidecar exists, it reports `found: false` without fabricating content.

## Scaffolding

```bash
omnitrace-toolkit plugins template my_plugin.py
```

or **Interactive → Plugin Manager → Create plugin template**. The generated file is immediately loadable and can be edited in place.

## Conflict handling

If a plugin extractor uses the same `name` as a built-in extractor, it is skipped and the dispatcher adds a note: plugins cannot silently shadow built-in engines.

## Plugin troubleshooting

- `plugins list` shows the exact load error for each plugin.
- A plugin that raises during import or construction is isolated; other plugins still load.
- If a plugin defines custom step names, add those steps to a custom workflow to run it selectively. Declare `"*"` in `steps` to run it on every extraction.
