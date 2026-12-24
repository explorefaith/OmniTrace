# OmniTrace Plugins

This directory is scanned for local extractor plugins (`*.py`, excluding names starting with `_`).

> Plugins are normal Python code and run with your user permissions. Only install or run plugins you trust.

## Included example: `sidecar_notes.py`

Looks for analyst notes placed next to an analysed file:

```text
file.ext.notes.txt    file.ext.notes.md
file.notes.txt        file.notes.md
```

When found, it records the sidecar path, SHA-256, size, text, entities and URLs under section `sidecar_notes`, and adds metadata `external_notes` with provenance `external`. The primary document text is not replaced. If no sidecar exists it reports `found: false`.

Try it:

```bash
cp examples/sample_plain.txt /tmp/demo.txt
printf 'Analyst note: cross-check the source.\n' > /tmp/demo.notes.txt
omnitrace-toolkit --no-color scan /tmp/demo.txt --no-ocr
```

## Plugin API (summary)

```python
PLUGIN = {"name": "my_plugin", "version": "1.0.0", "description": "..."}

class MyExtractor(BaseExtractor):
    name = "my_extractor"
    category = "document"   # image/document/spreadsheet/audio/video/archive/web/database/any
    provenance = "external"
    steps = ("my_step",)    # workflow step names; "*" runs always
    kinds = ()              # optional detected kinds filter

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result()
        result.data = {...}
        result.metadata = {...}
        return result

def get_extractors():
    return [MyExtractor]
```

## Managing plugins

```bash
omnitrace-toolkit plugins list
omnitrace-toolkit plugins reload
omnitrace-toolkit plugins enable sidecar_notes
omnitrace-toolkit plugins disable sidecar_notes
omnitrace-toolkit plugins template my_plugin.py
```

User plugins can also be placed in `~/.config/omnitrace/plugins/`.

Full documentation: [docs/PLUGINS.md](https://github.com/explorefaith/OmniTrace/blob/main/docs/PLUGINS.md).
