# Workflows

A workflow is a named, ordered pipeline of steps applied to one file. Workflows connect extractors, hashing, timestamp analysis, metadata assembly and report generation.

## Built-in workflows

| Name | Categories | Purpose | Default report |
|---|---|---|---|
| `image_full` | image | Properties, EXIF, XMP, IPTC, GPS, OCR, timestamps, hash, report | json |
| `image_metadata` | image | Same without OCR | json |
| `image_ocr` | image | Properties, OCR, timestamps, hash, report | json |
| `image_forensic` | image | Full image intelligence as HTML | html |
| `image_scene` | image | Image intelligence + optional local AI scene description | json |
| `document_full` | document | Metadata, text, links, tables, attachments, timestamps, hash | json |
| `spreadsheet_full` | spreadsheet | Sheets, cells, formulas, tables, timestamps, hash | json |
| `audio_full` | audio | Metadata, technical properties, timestamps, hash | json |
| `audio_transcribe` | audio | Audio + local Whisper transcription | json |
| `video_full` | video | Video metadata, subtitles, timestamps, hash | json |
| `video_frames` | video | Video analysis + still frame extraction | json |
| `archive_audit` | archive | Archive listing, tree, safety findings, timestamps, hash | json |
| `web_intel` | web | Page metadata, text, links, tables, images, timestamps, hash | json |
| `database_full` | database | Schema/tables, metadata, timestamps, hash | json |
| `forensic_triage` | * | Embedded metadata + hashes + timestamps, no OCR | json |
| `full_intelligence` | * | Every routed extractor, plugin, hash and timestamp stage (`*`) | json |

## How step filtering works

- A workflow step matches an extractor when the step name appears in the extractor's `steps` tuple.
- `*` is a wildcard: it runs every routed extractor and always-on plugin.
- Engine stages:
  - `hash` / `hashes` / `file_hash` / `integrity` — compute hashes (unless `--no-hash`)
  - `timestamp` / `timestamps` / `timeline` — timestamp analysis (unless `--no-timestamps`)
  - `metadata` — always assembled by `MetadataManager`
  - `report` — write the workflow's default report format
  - `json_report`, `csv_report`, `html_report`, `text_report` / `txt_report` — write that format
- If a custom workflow does **not** list `hash` or `timestamp`, those stages are skipped. Include them explicitly when needed.
- Optional extractors:
  - `transcribe` / `transcription` / `speech` adds audio transcription and enables it.
  - `frames` / `frame_extraction` / `thumbnails` adds video frame extraction and enables it.
  - `scene` / `caption` / `describe` / `visual_description` adds the optional local scene-description extractor.
- Plugin extractors run when their `steps` intersect the workflow, or always if they declare `"*"` in `steps` (the included `sidecar_notes` plugin does this).

## Step vocabulary

`properties`, `image_properties`, `exif`, `xmp`, `iptc`, `gps`, `ocr`, `svg`, `scene`, `caption`, `describe`,
`document`, `pdf`, `docx`, `pptx`, `txt`, `odt`, `odp`, `epub`, `doc`, `ppt`, `text`, `links`, `tables`, `attachments`, `markdown`,
`spreadsheet`, `xlsx`, `xls`, `ods`, `csv`, `tsv`, `sheets`, `cells`, `formulas`,
`audio`, `audio_metadata`, `metadata`, `transcribe`, `transcription`, `speech`,
`video`, `video_metadata`, `subtitles`, `subtitle`, `frames`, `frame_extraction`, `thumbnails`,
`archive`, `zip`, `tar`, `rar`, `listing`, `tree`, `stream`,
`web`, `html`, `images`,
`database`, `sqlite`, `json`, `xml`, `schema`,
`timestamp`, `timestamps`, `timeline`, `hash`, `hashes`, `integrity`, `file_hash`,
`report`, `json_report`, `csv_report`, `html_report`, `text_report`, `txt_report`.

Unknown step names are allowed for plugin steps but generate a warning when they match nothing for a file type.

## Creating custom workflows

### CLI

```bash
python main.py workflow create evidence_pack \
  --steps "properties -> exif -> gps -> ocr -> timestamp -> hash -> json_report" \
  --categories image \
  --title "Evidence Pack" \
  --description "Image evidence pipeline" \
  --format json

python main.py workflow run evidence_pack examples/sample_image.jpg --output ./reports
```

Steps can be separated by `->`, `,`, `;`, `|`, or newlines.

### Interactive

**Main menu → Workflow Manager → Create custom workflow** prompts for name, title, steps, categories, report format, and description.

### Storage format

Custom workflows are stored in `~/.config/omnitrace/workflows.toml`:

```toml
version = 1

[workflows.evidence_pack]
title = "Evidence Pack"
description = "Image evidence pipeline"
steps = ["properties", "exif", "gps", "ocr", "timestamp", "hash", "json_report"]
categories = ["image"]
output_format = "json"
created_at = "2026-01-01T12:00:00+00:00"
```

Built-in names are reserved and cannot be overwritten or deleted. Workflow names must be 2–48 characters: lowercase letters, digits, `_` or `-`.

## Examples

```bash
# Image -> EXIF -> GPS -> OCR -> Timestamp -> Hash -> JSON Report
python main.py workflow create image_chain \
  --steps "exif -> gps -> ocr -> timestamp -> hash -> json_report" --categories image
python main.py workflow run image_chain photo.jpg --output ./out

# PDF -> Text -> Metadata -> Links -> Tables -> HTML Report
python main.py workflow create pdf_chain \
  --steps "document -> text -> metadata -> links -> tables -> html_report" --categories document
python main.py workflow run pdf_chain report.pdf --output ./out
```

## Workflow run output

`WorkflowRunner.run()` returns a `WorkflowRun` containing:

- `steps_planned`, `steps_completed` (per-step status and detail)
- `report_paths`
- `warnings`
- `result` (full `ExtractionResult`)
- timing information

Reports are written to the output directory (default `reports_output/` relative to the current directory) unless `generate_report=False` is passed programmatically.
