```text
+--------------------------------------------------+
|                                                  |
|    OMNITRACE                                     |
|    UNIVERSAL DATA INTELLIGENCE                   |
|                                                  |
|    [ FILE ] ---> [ SCAN ] ---> [ ANALYZE ]       |
|                                                  |
|    Explore. Extract. Understand.                 |
|                                                  |
+--------------------------------------------------+
```

# OmniTrace

**Universal Data Extraction & Digital Forensics Toolkit**

`Explore. Extract. Understand.`

**Version:** 1.0.0  
**Creator:** [@explorefaith](https://github.com/explorefaith)  
**GitHub:** [github.com/explorefaith](https://github.com/explorefaith)  
**Instagram:** [instagram.com/explorefaith](https://instagram.com/explorefaith)  
**License:** MIT

OmniTrace is a local-first, modular Python application for extracting metadata, text, structure, location data, and forensic facts from files. It provides a premium interactive terminal interface and a complete command-line interface, both backed by one central extraction engine.

It is built as a real, working toolkit: every menu option is connected to actual extraction, analysis, reporting, or configuration logic. Optional features clearly report when their external dependency is unavailable instead of producing placeholder results.

---

## Table of Contents

1. [What OmniTrace Does](#what-omnitrace-does)
2. [Feature Overview](#feature-overview)
3. [Requirements](#requirements)
4. [Installation](#installation)
5. [Quick Start](#quick-start)
6. [Interactive Terminal Interface](#interactive-terminal-interface)
7. [Command-Line Reference](#command-line-reference)
8. [Connected Workflows](#connected-workflows)
9. [Reports](#reports)
10. [Python Library API](#python-library-api)
11. [Sample Files](#sample-files)
12. [Project Structure](#project-structure)
13. [Configuration & Themes](#configuration--themes)
14. [Plugins](#plugins)
15. [Privacy, Security & Limitations](#privacy-security--limitations)
16. [Testing](#testing)
17. [Building & Publishing to PyPI](#building--publishing-to-pypi)
18. [Troubleshooting](#troubleshooting)
19. [Documentation](#documentation)
20. [Acknowledgements](#acknowledgements)

---

## What OmniTrace Does

Give OmniTrace a file. It will:

1. **Detect** the real format from magic bytes and container structure, not just the extension.
2. **Route** the file to the right extraction engines.
3. **Extract** embedded metadata, visible text, tables, links, media properties, archive listings, web page data, and more.
4. **Analyze** integrity hashes, duplicate content, timestamps, provenance, and metadata differences.
5. **Unify** the results into one typed, provenance-aware result object.
6. **Report** in JSON, CSV, TXT, or a self-contained HTML report.

The original file is never modified. Hashing and inspection stream or open files read-only. SQLite databases are inspected from a temporary snapshot copy.

---

## Feature Overview

### Image Intelligence
- JPEG, PNG, TIFF, WebP, GIF, BMP, HEIC/HEIF, AVIF, ICO, PSD, SVG
- EXIF: camera make/model, lens make/model/specification, ISO, aperture, shutter speed, focal length, exposure program, metering, flash, white balance, orientation, serial numbers, artist, copyright, software, embedded timestamps
- GPS: latitude, longitude, altitude, altitude reference, GPS UTC time, speed, image direction, map links (OpenStreetMap, Google Maps, geo URI)
- XMP: titles, creators, descriptions, keywords, rights, creator tool, editing history, rating, location, XMP GPS fallback
- IPTC IIM: object name, by-line, keywords, caption, credit, source, copyright, city/state/country, dates
- Image properties: dimensions, megapixels, color mode, DPI, frames, transparency, ICC profile, computed brightness and dominant colors
- OCR via local Tesseract: visible text, mean confidence, bounding boxes, emails, phone numbers, URLs
- File hashes, duplicate detection (SHA-256 and perceptual dHash), optional local AI scene description (opt-in, clearly marked `inferred`)
- SVG static inspection (never executes scripts)

### Document Intelligence
- **PDF** (PyMuPDF): metadata, page count, extracted text, headings, outline/bookmarks, links, tables, embedded attachments, scanned-page OCR, PDF permissions/encryption status
- **DOCX** (python-docx): core properties, paragraphs, headings, tables, hyperlinks, headers/footers, embedded objects, images
- **PPTX** (python-pptx): slide metadata, slide titles, text, speaker notes, tables, links, media, embedded objects
- **TXT / Markdown / RTF**: encoding detection, BOM/line endings, word/line counts, YAML front matter, headings, Markdown tables, links, entities
- **ODT / ODP / EPUB**: parsed directly from ZIP/XML; metadata, text, headings, tables, links
- Legacy `.doc` / `.ppt` supported when optional `antiword` / `catppt` binaries are installed

### Spreadsheet Intelligence
- **XLSX / XLSM**: sheets, hidden/very-hidden sheets, cells, formulas, cached values where present, merged cells, Excel tables, defined names, workbook metadata, macro detection (macros are never executed)
- **XLS**: sheets, hidden sheets, values, dates (formula text is unavailable in the `xlrd` backend)
- **ODS**: sheets, hidden sheets, repeated rows/cells, values, OpenFormula formulas with cached values
- **CSV / TSV**: encoding, delimiter detection, headers, preview rows, ragged-row detection, field statistics, entities
- **CSV & structured JSON export** of every sheet (`spreadsheet --export DIR` or interactive menu)
- Formulas are always reported as text and are never evaluated

### Audio & Video Intelligence
- Audio: MP3, WAV, FLAC, OGG, M4A, AIFF, MIDI via FFprobe (Mutagen fallback): duration, codec, bitrate, sample rate, channels, bit depth, tags, chapters, embedded cover art streams, creation time
- Video: MP4, MKV/WebM, MOV, AVI, FLV, WMV, MPEG, TS: codecs, resolution, rotation-aware display size, frame rate, bitrate, audio channels, chapters, tags, creation time
- Subtitles: sidecar SRT/VTT/ASS/SSA and embedded text subtitle streams; cue timing and text
- Video frame extraction at chosen or evenly spaced media timestamps (JPEG, never overwrites)
- Optional local speech transcription via `faster-whisper` or Whisper (no fake transcripts; clearly unavailable when not installed)

### Archive Explorer
- ZIP, TAR (plain, gzip, bzip2, xz), RAR (with `rarfile` + an `unrar`-compatible backend), gzip/bzip2/xz/zstd single streams
- Entry listing, folder tree visualization, compression statistics, nested archive detection
- Safety analysis: path traversal, absolute/drive paths, symlinks/hardlinks/special files, encrypted members, entry limits, total-size limits, compression-ratio bomb indicators
- Optional safe extraction into a new/empty directory: never overwrites, skips links and encrypted members, enforces limits before and during writing
- Extracted content is never executed

### Web Data Intelligence
- Local HTML or explicitly authorized public URLs
- Titles, meta description, author, keywords, canonical URL, favicon, language, charset, viewport, robots
- Open Graph, Twitter Cards, JSON-LD structured data
- Visible text, headings, links (internal/external/contact/relative/fragment/unsafe-scheme), images, tables with rowspan/colspan handling, forms (values are never captured), scripts/stylesheets listed but never fetched or executed
- URL fetching uses configurable timeout, response-size cap, redirect limit, content-type allow-list, polite rate limiting, no credentials/cookies, no automatic proxy/auth inheritance
- Private/loopback addresses are blocked by default (`web.allow_private_addresses=false`); `web --allow-private` exists only for trusted local testing
- Never bypasses logins, paywalls, 401/403, 429, or access controls

### Database Explorer
- **SQLite**: schema, tables, views, triggers, indexes, columns, row counts, bounded row samples, PRAGMA facts, quick integrity check; opened from a temporary snapshot copy (including `-wal`/`-shm` if present), original never written
- **JSON / JSON Lines**: validation, structure tree, key/type analysis, node/depth estimates, duplicate-key detection, tabular records preview, top-level metadata fields, URL entities
- **XML**: secure parsing with DTD/ENTITY declarations refused (XXE/entity-expansion protection), namespaces, element/attribute census, structure tree, metadata fields, feeds (RSS/Atom), links

### Digital Forensics Tools
- SHA-256, SHA-1, MD5, SHA-512, SHA-384, SHA3-256, BLAKE2b streaming hashing
- Constant-time integrity verification with algorithm inference from digest length
- Magic-byte signature identification and extension-mismatch detection
- Exact duplicate groups (size + SHA-256) and perceptual image similarity (64-bit dHash, configurable Hamming threshold)
- Timestamp analysis separating filesystem facts (mtime/atime/ctime/birth time) from embedded metadata; chronological timeline and comparisons with explicit caveats
- Field-level metadata comparison between two files (metadata, GPS, timestamps, hashes, sections, text, OCR)
- Coordinate parser for decimal, DMS, geo URIs and map URLs
- Provenance labels on every extracted metadata field

### Batch Processing
- Single file, multiple files, directories, multiple directories, supported archives
- Recursive scanning, hidden-file control, extension and glob filters, worker threads
- Per-file error isolation (one broken file never crashes the batch)
- Optional safe archive expansion and member analysis
- Batch summary and per-file reports

---

## Requirements

### Python
- **Python 3.11 or newer** (developed and tested on Python 3.14)
- Core Python dependencies are listed in [`requirements.txt`](requirements.txt)

### External tools (optional but recommended)

| Tool | Used for | Required? |
|---|---|---|
| `tesseract` | OCR from images and scanned PDF pages | Optional; OCR is skipped/unavailable without it |
| `ffmpeg` + `ffprobe` | Audio/video metadata, subtitles, frame extraction | Required for audio/video features |
| `exiftool` | Optional EXIF enrichment | Optional |
| `unrar` / `unar` / `bsdtar` / `7z` | RAR listing/extraction backend | Required for RAR |
| `antiword` | Legacy `.doc` text extraction | Optional |
| `catppt` | Legacy `.ppt` text extraction | Optional |
| `7z` / `7zz` | 7-Zip archives | Not implemented in this build (detected but not parsed) |

The **Settings → Dependency check** menu and `python main.py doctor` show exactly what is available.

---

## Installation

> **PyPI package name:** the distribution is named **`omnitrace-toolkit`** (import package `omnitrace_toolkit`, CLI `omnitrace-toolkit`). The bare name `omnitrace` is already taken on PyPI by an unrelated project, so using it would conflict. The product and repository remain **OmniTrace**.

### Install from PyPI (once published)

```bash
python -m pip install omnitrace-toolkit

# Optional extras
python -m pip install "omnitrace-toolkit[transcription]"
python -m pip install "omnitrace-toolkit[scene]"

omnitrace-toolkit --version
omnitrace-toolkit
```

### Linux

```bash
git clone https://github.com/explorefaith/OmniTrace.git
cd OmniTrace

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# Optional system tools (examples)
# Arch / CachyOS:
sudo pacman -S ffmpeg tesseract tesseract-data-eng unrar
# Debian / Ubuntu:
sudo apt install ffmpeg tesseract-ocr tesseract-ocr-eng unrar
# Fedora:
sudo dnf install ffmpeg tesseract tesseract-langpack-eng unrar
```

Run:

```bash
python main.py
```

### Windows

```powershell
git clone https://github.com/explorefaith/OmniTrace.git
cd OmniTrace

py -3.11 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# Recommended external tools (install with winget):
winget install Gyan.FFmpeg
winget install UB-Mannheim.TesseractOCR
# Add the Tesseract install folder (e.g. C:\Program Files\Tesseract-OCR) to PATH.
```

Run:

```powershell
python main.py
```

### Editable install / `omnitrace-toolkit` command

```bash
python -m pip install -e .
omnitrace-toolkit --version
python -m omnitrace_toolkit --version
```

### Optional extras

```bash
# Local speech transcription
python -m pip install -e ".[transcription]"

# Optional local AI scene description (large download; requires local model weights)
python -m pip install -e ".[scene]"

# Development / tests
python -m pip install -r requirements-dev.txt
```

### Verify the installation

```bash
python main.py --version              # repository checkout
omnitrace-toolkit --version           # installed package
python -m omnitrace_toolkit doctor
python -m pytest
```

---

## Quick Start

In a repository checkout, `python main.py` and the installed `omnitrace-toolkit` command are equivalent:

```bash
# Repository checkout
python main.py
python main.py scan photo.jpg

# Installed package
omnitrace-toolkit
omnitrace-toolkit scan photo.jpg
python -m omnitrace_toolkit scan photo.jpg
```

```bash
# Launch the interactive interface
python main.py

# Auto-detect and analyse any file
python main.py scan photo.jpg
python main.py scan document.pdf --format json,html --output ./reports

# Specialized commands
python main.py image photo.jpg
python main.py metadata document.pdf
python main.py document report.docx --no-ocr
python main.py spreadsheet budget.xlsx
python main.py spreadsheet budget.xlsx --export ./sheets
python main.py audio track.mp3
python main.py audio track.mp3 --transcribe
python main.py video clip.mp4 --frames --frame-count 6
python main.py archive bundle.zip
python main.py extract-archive bundle.zip --output ./extracted --yes
python main.py database app.sqlite
python main.py web https://example.com/page.html --yes

# Forensics and batch
python main.py batch ./files/ --format json,html --output ./reports
python main.py hash archive.zip
python main.py hash archive.zip --verify <expected-sha256>
python main.py compare file1.jpg file2.jpg
python main.py duplicates ./photos/
python main.py coords "34.0522, -118.2437"
python main.py frames clip.mp4 --output ./frames --count 4

# Reports
python main.py report ./files/ --format json,csv,txt,html --output ./reports
python main.py report ./reports/omnitrace_photo_jpg_...json --format html --output ./rerendered

# Themes, workflows, plugins
python main.py themes
python main.py --theme dark themes --set dark
python main.py workflow list
python main.py plugins list
```

Global options must come **before** the subcommand:

```bash
python main.py --no-color scan photo.jpg
python main.py --theme monochrome scan photo.jpg
python main.py --verbose scan photo.jpg
```

---

## Interactive Terminal Interface

Start with:

```bash
python main.py
```

The startup shows the ASCII OmniTrace logo and tagline. The main menu contains 18 connected sections:

| # | Section | Purpose |
|---|---|---|
| 1 | Dashboard | Status, capabilities, quick actions |
| 2 | Universal Extractor | Auto-detect any file, run workflows, custom pipelines, public URL analysis |
| 3 | Image Intelligence | Full image analysis, metadata-only, OCR focus, GPS, custom steps, optional scene description |
| 4 | Document Intelligence | PDF/DOCX/PPTX/TXT/ODT/EPUB plus Spreadsheet Intelligence submenu |
| 5 | Audio & Video Analysis | Audio, transcription, video, subtitles, frame extraction |
| 6 | Archive Explorer | Listing, tree, safety analysis, member inspection, safe extraction |
| 7 | Web Data Extractor | Local HTML and explicitly authorized public URLs |
| 8 | Database Explorer | SQLite, JSON/JSONL, XML |
| 9 | Digital Forensics | Signatures, hashes, duplicates, timestamps, provenance, coordinates, batch triage |
| 10 | Batch Processing | Files/directories/archive expansion with error isolation |
| 11 | Metadata Comparison | Field-by-field comparison of two files |
| 12 | Hash & Integrity Tools | Hashing, verification, hash comparison |
| 13 | Workflow Manager | List, run, create, show, delete workflows |
| 14 | Report Generator | Reports from file, directory, or existing JSON result |
| 15 | Plugin Manager | List, reload, enable/disable, create plugin template |
| 16 | Theme & Appearance | Classic, Dark, Monochrome, High Contrast; custom themes; no-color toggle |
| 17 | Settings | View/change settings, dependency check, config paths, reset user settings |
| 18 | About OmniTrace | Version, creator, license, documentation, acknowledgements |

Navigation is breadcrumb-style (`OmniTrace > Image Intelligence`). Enter `0` at any menu to go back or exit. After each extraction you can save reports, inspect structured sections, export extracted text, and view GPS/map links.

---

## Command-Line Reference

### `scan`
```text
python main.py scan PATH
  --format, -f       json,csv,txt,html or all
  --output, -o       report output directory
  --workflow, -w     workflow name
  --extractors, -e   custom step pipeline, e.g. "exif,gps,ocr,timestamp,hash"
  --no-ocr           disable OCR
  --no-hash          skip hashing
  --no-timestamps    skip timestamp analysis
  --print-json       print extraction result JSON to stdout
```

### Type-specific commands
- `image PATH` — default workflow `image_full`; supports `--no-ocr`, `--workflow`, `--format`, `--output`, `--print-json`
- `metadata PATH` — default workflow `forensic_triage`; OCR off unless `--ocr`
- `document PATH` — default workflow `document_full`; `--no-ocr`
- `spreadsheet PATH` — default workflow `spreadsheet_full`; `--export DIR` writes CSV + structured JSON for every sheet
- `audio PATH` — default workflow `audio_full`; `--transcribe [--model NAME] [--language CODE]`
- `video PATH` — default workflow `video_full`; `--frames [--frames-dir DIR] [--frame-count N]`
- `archive PATH` — default workflow `archive_audit`
- `database PATH` — default workflow `database_full`

All type-specific commands support `--format`, `--output`, `--workflow`, `--print-json` and validate the detected category.

### `web URL`
Explicitly fetch a public URL and analyse it locally.

```text
python main.py web https://example.com/page.html --yes
  --yes, -y          confirm network authorization non-interactively
  --allow-private    allow private/loopback targets for trusted local testing only
  --format, -o       report options
  --workflow, -w     override workflow
```

Without `--yes` in a non-interactive shell the command refuses to make a request. In an interactive terminal it asks for confirmation. The default workflow is chosen from the response content type (HTML → web_intel, JSON/XML → database_full, text → document_full).

### `batch PATHS...`
```text
python main.py batch ./files/ ./more/ --format all --output ./reports
  --recursive/--no-recursive
  --workers, -j N
  --expand-archives      safely expand ZIP/TAR/RAR and analyse members
  --include-hidden
  --ext jpg,png,pdf
  --exclude "*.tmp,node_modules/*"
  --workflow NAME
  --no-ocr
  --no-reports
```

### `hash PATHS...`
```text
python main.py hash file.bin --algorithms sha256,sha1,md5
python main.py hash file.bin --verify <hex-digest> [--algorithm sha256]
python main.py hash ./dir/ --recursive --ext pdf --print-json
```
Exit code is `0` on match and `1` on mismatch/invalid verification.

### `compare FILE1 FILE2`
```text
python main.py compare a.json b.json [--ocr] [--output-json diff.json]
```
Compares metadata fields, GPS, timestamps, hashes, structured sections, text and OCR.

### `report INPUTS...`
```text
python main.py report file.pdf ./dir/ --format json,csv,txt,html --output ./reports
python main.py report ./reports/omnitrace_file_pdf_...json --format html --output ./rerender
```
Existing OmniTrace JSON reports are loaded and re-rendered; other files are analysed with error isolation.

### `frames VIDEO --output DIR`
```text
python main.py frames clip.mp4 --output ./frames --count 4
python main.py frames clip.mp4 --output ./frames --times 1.5,10,30.25 --max-width 1280
```

### `workflow`
```text
python main.py workflow list
python main.py workflow show NAME
python main.py workflow create NAME --steps "exif -> gps -> ocr -> hash -> json_report" --categories image
python main.py workflow run NAME FILE --output ./reports [--format json,html] [--no-ocr]
python main.py workflow delete NAME --yes
```

### `plugins`
```text
python main.py plugins list
python main.py plugins reload
python main.py plugins enable NAME
python main.py plugins disable NAME
python main.py plugins template my_plugin.py
```

### Other commands
- `themes [--set NAME | --preview NAME]`
- `duplicates PATHS... [--similar/--no-similar] [--threshold 8] [--print-json]`
- `coords "34.0522, -118.2437"`
- `doctor`
- `about`
- `interactive`

---

## Connected Workflows

Workflows connect extractors, forensic stages, and report generation into reusable pipelines. Built-ins include:

- `image_full` — properties → EXIF → XMP → IPTC → GPS → OCR → timestamps → hash → metadata → report
- `image_metadata` — same without OCR
- `image_ocr` — properties → OCR → timestamps → hash → report
- `image_forensic` — full image intelligence as HTML
- `image_scene` — image intelligence + optional local AI scene description (`inferred`)
- `document_full` — document → metadata → text → links → tables → attachments → timestamps → hash → report
- `spreadsheet_full` — spreadsheet → metadata → sheets → cells → formulas → tables → timestamps → hash → report
- `audio_full`, `audio_transcribe`
- `video_full`, `video_frames`
- `archive_audit`
- `web_intel`
- `database_full`
- `forensic_triage` — cross-format embedded metadata + hashes + timestamps, no OCR
- `full_intelligence` — every routed extractor, plugin, hash and timestamp stage

Custom workflow example:

```bash
python main.py workflow create evidence_pack \
  --steps "properties -> exif -> gps -> ocr -> timestamp -> hash -> json_report" \
  --categories image --title "Evidence Pack"
python main.py workflow run evidence_pack examples/sample_image.jpg --output ./reports
```

Custom workflows are stored in `~/.config/omnitrace/workflows.toml` (or `$XDG_CONFIG_HOME/omnitrace/workflows.toml` / `$OMNITRACE_CONFIG_DIR/workflows.toml`).

See [`docs/WORKFLOWS.md`](docs/WORKFLOWS.md) for step vocabulary and TOML format.

---

## Reports

All report formats are generated locally.

- **JSON** — complete `ExtractionResult` plus report metadata; ideal for automation and re-rendering
- **CSV** — one row per analysed file with common columns, hashes, GPS, OCR text, warnings, errors, missing fields, `metadata_json`, `field_provenance_json`, `gps_json`
- **TXT** — branded, readable report with all sections, provenance labels, hashes, GPS, OCR, timestamps, engines, warnings, missing fields and structured JSON excerpts
- **HTML** — self-contained, responsive, print-friendly report with embedded CSS, no external scripts/styles, escaped untrusted values, provenance badges, collapsible structured sections

Reports include file facts, detected type, metadata with provenance, GPS when available, OCR results, timestamps, extraction engine details, warnings, missing metadata fields, and hashes. Existing files are never overwritten; a numeric suffix is added.

---

## Python Library API

Install the package and use OmniTrace directly from Python — no CLI required:

```bash
python -m pip install omnitrace-toolkit
```

```python
import omnitrace_toolkit as ot

# One-call extraction (auto-detect, route, hash, timestamps, metadata)
result = ot.analyze("photo.jpg")
print(result.metadata["camera_model"])
print(result.gps["latitude"], result.gps["longitude"])
print(result.hashes["sha256"])

# Metadata-only convenience (OCR off by default)
meta = ot.extract_metadata("document.pdf")
print(meta["title"], meta["author"])

# Integrity hashing and constant-time verification
digests = ot.hash_file("archive.zip", ["sha256", "sha512"])
check = ot.verify_file("archive.zip", digests["sha256"])
assert check["verified"]

# Reports: JSON / CSV / TXT / HTML
paths = ot.generate_report(result, "reports", "json,html")

# Workflows
run = ot.run_workflow(
    "image_full",
    "photo.jpg",
    output_dir="reports",
    formats=["json", "html"],
    options={"ocr_enabled": False},
)
print(run.steps_completed)

# Batch with per-file error isolation
summary = ot.batch_analyze(["./files", "./more"], max_workers=4)
print(summary.succeeded, summary.failed)

# Compare two files
diff = ot.compare_files("a.json", "b.json", include_results=True)

# Safe archive extraction
extracted = ot.extract_archive("bundle.zip", "extracted")

# Discovery helpers
print(ot.list_workflows())
print(ot.list_themes())
print(ot.detect_file_type("mystery.bin"))

# Reusable facade
ot_client = ot.OmniTrace()
res = ot_client.analyze("video.mp4", options={"ocr_enabled": False})
```

Main exports: `analyze`, `scan`, `extract_metadata`, `detect_file_type`, `hash_file`, `verify_file`, `compare_files`, `generate_report`, `batch_analyze`, `run_workflow`, `analyze_url`, `extract_archive`, `find_duplicates`, `analyze_timestamps`, `parse_location`, `list_workflows`, `list_themes`, `OmniTrace`, `OmniTraceEngine`, `ConfigManager`, `ExtractionResult`, `BatchSummary`, `WorkflowRun`, and all Pydantic models.

`ExtractionResult` is a Pydantic model with `.to_dict()`, `.model_dump()`, `.sections`, `.metadata`, `.field_provenance`, `.gps`, `.ocr`, `.hashes`, `.timestamps`, `.tables`, `.links`, `.warnings`, `.errors`, and `.missing_fields`.

---

## Sample Files

The [`examples/`](examples/) directory contains 19 synthesized sample files covering every major engine. Regenerate them at any time:

```bash
python scripts/generate_examples.py --force
```

See [`examples/README.md`](examples/README.md) for the full list.

---

## Project Structure

```text
OmniTrace/
|-- main.py                     Repository entry point (calls omnitrace_toolkit CLI)
|-- requirements.txt / requirements-dev.txt / pyproject.toml / LICENSE / README.md
|
|-- omnitrace_toolkit/          Installable Python package (import omnitrace_toolkit)
|   |-- __init__.py             Public library exports
|   |-- api.py                  High-level Python API (analyze, batch, hash, report, ...)
|   |-- __main__.py             python -m omnitrace_toolkit
|   |-- py.typed                PEP 561 typing marker
|   |
|   |-- core/
|   |   |-- engine.py           Central extraction pipeline
|   |   |-- dispatcher.py       File-type routing to extractors and plugins
|   |   |-- file_detector.py    Magic-byte + container detection
|   |   |-- metadata_manager.py Unified metadata, provenance, missing fields
|   |   |-- workflow.py         Workflow manager and runner
|   |   |-- plugin_manager.py   Local extractor plugin loader
|   |   |-- config_manager.py   TOML config layering and persistence
|   |   |-- theme_manager.py    Theme loading, validation and customization
|   |   |-- logger.py           Structured logging with secret redaction
|   |   |-- models.py           Pydantic result contracts
|   |   |-- constants.py / utils.py
|   |
|   |-- extractors/
|   |   |-- base.py             BaseExtractor / ModuleResult / context
|   |   |-- media_common.py     Shared FFprobe/FFmpeg helpers
|   |   |-- images/             exif, gps, xmp, iptc, ocr, image_properties, svg, scene
|   |   |-- documents/          pdf, docx, pptx, txt, other (ODT/ODP/EPUB/DOC/PPT)
|   |   |-- spreadsheets/       xlsx, xls, ods, csv, export
|   |   |-- audio/              metadata, transcription
|   |   |-- video/              metadata, subtitles, frames
|   |   |-- archives/           zip, tar, rar, stream, common safety
|   |   |-- web/                html, metadata, links, tables, fetch
|   |   |-- databases/          sqlite, json, xml
|   |
|   |-- tools/                  file_hash, duplicate_detector, timestamp_analyzer,
|   |                           location_parser, batch_processor, metadata_comparator
|   |-- reports/                json_report, csv_report, text_report, html_report, generator
|   |-- ui/
|   |   |-- context.py / display.py
|   |   |-- app.py              Interactive main menu
|   |   |-- cli.py              Typer CLI
|   |   |-- sections/           18 interactive section modules + shared helpers
|   |
|   |-- themes/                 classic.toml, dark.toml, monochrome.toml, high_contrast.toml
|   |-- config/settings.toml    Packaged defaults
|   |-- plugins/sidecar_notes.py Working example plugin (bundled package data)
|
|-- tests/                      168 automated tests
|-- examples/                   Synthesized sample files
|-- docs/                       Architecture, usage, workflows, plugins, security, troubleshooting, development
|-- scripts/generate_examples.py
```

---

## Configuration & Themes

Defaults live in [`omnitrace_toolkit/config/settings.toml`](omnitrace_toolkit/config/settings.toml). User overrides are saved to `~/.config/omnitrace/settings.toml` (or `$XDG_CONFIG_HOME/omnitrace/settings.toml` / `$OMNITRACE_CONFIG_DIR`).

Layering: **packaged defaults → user settings → runtime CLI overrides**.

Themes are TOML files in [`omnitrace_toolkit/themes/`](omnitrace_toolkit/themes/):

- **Classic** — professional and minimal
- **Dark** — low-glare violet/teal palette
- **Monochrome** — black, white and grey
- **High Contrast** — accessibility-focused maximum contrast

Customize colors, panel border, and header style in **Theme & Appearance → Customize / create theme**. Custom themes are saved under `~/.config/omnitrace/themes/`. Use `--no-color` for terminals without color support.

---

## Plugins

Plugins are local Python modules loaded from [`omnitrace_toolkit/plugins/`](omnitrace_toolkit/plugins/) (bundled example) and `~/.config/omnitrace/plugins/` (user plugins). A plugin exposes `get_extractors()` returning `BaseExtractor` subclasses or instances.

Included working plugin: [`omnitrace_toolkit/plugins/sidecar_notes.py`](omnitrace_toolkit/plugins/sidecar_notes.py) reads optional analyst sidecar files (`photo.jpg.notes.txt`, `photo.notes.md`, etc.) and marks them with `external` provenance.

Create a starter with `python main.py plugins template my_plugin.py` or **Plugin Manager → Create plugin template**. Only install plugins you trust — plugins execute as normal Python code.

See [`docs/PLUGINS.md`](docs/PLUGINS.md).

---

## Privacy, Security & Limitations

### Privacy
- **Local-first:** files are never uploaded automatically.
- **No telemetry:** OmniTrace makes no outbound connections except the explicit `web`/URL action you authorize.
- **No secret logging:** log messages pass through secret redaction; URL fetching sends no cookies, credentials, or auth headers.
- **Read-only originals:** files are opened read-only; SQLite uses a temporary snapshot copy; PDF attachment/frame/archive outputs go only to paths you choose and never overwrite existing files.
- **Explicit provenance:** embedded metadata, filesystem timestamps, computed observations, OCR text, external sidecars, and AI-inferred descriptions are clearly separated.

### Security protections
- Path traversal/absolute/drive-path rejection in archive listing and extraction
- Zip-bomb indicators (entry count, total uncompressed size, compression ratio) and preflight refusal
- Symlink/hardlink/special-file skipping during extraction; non-empty output directories refused
- XML DTD/ENTITY declarations refused (XXE/entity-expansion protection)
- Spreadsheet macros are never executed; VBA presence is only reported
- HTML report values are escaped; scripts/links in parsed HTML are never executed or automatically fetched
- PDF passwords are never stored or logged; encrypted PDFs without a supplied password are skipped with a clear warning
- URL credentials rejected; private/loopback addresses blocked by default; TLS verification via `requests` defaults; 401/403/429 not bypassed

### Honest limitations
- **7-Zip** archives are detected but not parsed; **ISO** images are detected but not parsed.
- **Legacy `.doc` / `.ppt`** require optional `antiword` / `catppt`; binary metadata for those formats is not parsed.
- **RAR** requires `rarfile` plus an `unrar`-compatible executable.
- **Transcription** and **AI scene description** are optional and clearly unavailable when their engines/models are absent. No transcript or caption is ever fabricated.
- **OCR** uses Tesseract; accuracy depends on image quality and installed language data. Low-confidence results are flagged.
- **PDF table detection** relies on PyMuPDF's layout heuristics; complex or borderless tables may be missed.
- **Legacy `.xls`** formula expressions are not available through `xlrd`; cached values are shown.
- **Filesystem timestamps** describe the local copy, not necessarily original creation. POSIX `ctime` is inode-change time, not creation time. These facts are stated in every timestamp report.
- **File names** are not treated as embedded metadata. Missing fields are reported, never invented.
- GPS coordinates are embedded metadata and are not independently verified. Map links are generated locally and not opened automatically.

See [`docs/SECURITY_AND_PRIVACY.md`](docs/SECURITY_AND_PRIVACY.md) for details.

---

## Testing

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

The test suite contains **168 tests** covering detection, extraction, OCR, GPS/XMP fallback, documents, spreadsheets, media, subtitles/frames, archive safety (traversal, bombs, symlinks, encryption flags), web fetching and SSRF defaults, SQLite immutability, XML XXE refusal, workflows, plugins, batch error isolation, comparison, all four report formats, themes/config, CLI commands, and interactive startup/extraction flows.

Useful commands:

```bash
python -m pytest -q
python -m pytest tests/test_image_extraction.py -v
python -m compileall -q core extractors tools reports ui
```

---

## Building & Publishing to PyPI

See [`docs/PUBLISHING.md`](docs/PUBLISHING.md) for the full release checklist. The project is already configured as a PEP 517/518 package (`pyproject.toml`). Build and validate locally:

```bash
python -m pip install -r requirements-dev.txt      # includes build + twine
python -m build                                    # creates dist/*.whl and dist/*.tar.gz
python -m twine check dist/*
```

Test the wheel in a clean environment before uploading:

```bash
python -m venv /tmp/omnitrace-wheel-test
source /tmp/omnitrace-wheel-test/bin/activate      # Windows: ...\Scripts\activate
python -m pip install dist/omnitrace_toolkit-1.0.0-py3-none-any.whl
omnitrace-toolkit --version
python -c "import omnitrace_toolkit as ot; print(ot.__version__)"
```

Publish (requires a PyPI API token; never commit tokens):

```bash
# Optional: TestPyPI first
python -m twine upload --repository testpypi dist/*

# Production PyPI
python -m twine upload dist/*
```

PyPI credentials are configured via `~/.pypirc`, `TWINE_USERNAME=__token__`, and `TWINE_PASSWORD=pypi-...` (or trusted publishing in GitHub Actions). OmniTrace does not upload anything automatically.

**Name note:** `omnitrace` is already occupied on PyPI, so this package publishes as **`omnitrace-toolkit`** with import namespace **`omnitrace_toolkit`** and console command **`omnitrace-toolkit`**. Before releasing, verify the name is still available.

Included package data: `config/settings.toml`, all `themes/*.toml`, and the bundled `plugins/sidecar_notes.py` + plugin README. The wheel is pure Python (`py3-none-any`).

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError` | Install the package (`python -m pip install omnitrace-toolkit` or `python -m pip install -e .`) and activate the right virtualenv |
| OCR unavailable | Install `tesseract` on PATH, or set `ocr.tesseract_cmd` to its absolute path |
| Audio/video unavailable | Install `ffmpeg` and `ffprobe`; optionally set `ffmpeg.ffmpeg_cmd` / `ffmpeg.ffprobe_cmd` |
| RAR unavailable | Install `unrar` (or `unar`/`bsdtar`/`7z`) on PATH and keep `rarfile` installed |
| PDF text/table missing | The PDF may be image-only (enable OCR) or encrypted (supply a password programmatically via `options={"pdf_password": ...}`) |
| Transcription unavailable | Install optional `faster-whisper` or `openai-whisper`; models are loaded locally by those tools |
| Scene description unavailable | Install `transformers` and `torch` and pre-cache a local image-captioning model; no automatic model download is performed |
| Colors look wrong / no color | Use `--no-color` or switch themes: `python main.py themes --set classic` |
| Terminal output is narrow | Widen the terminal; reports contain complete values where tables wrap/truncate |
| Web fetch blocked for localhost | Default blocks private addresses. Use `--allow-private` for trusted local testing or set `web.allow_private_addresses=true` |
| User settings seem wrong | Settings → Reset user settings, or delete `~/.config/omnitrace/settings.toml` |
| Plugin not loading | `python main.py plugins list` shows the exact error; plugins must expose `get_extractors()` |

More detail: [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

---

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — pipeline, data model, routing, extension points
- [`docs/USAGE.md`](docs/USAGE.md) — CLI and interactive walkthrough
- [`docs/WORKFLOWS.md`](docs/WORKFLOWS.md) — built-ins, custom TOML, step vocabulary
- [`docs/PLUGINS.md`](docs/PLUGINS.md) — plugin API and example
- [`docs/SECURITY_AND_PRIVACY.md`](docs/SECURITY_AND_PRIVACY.md) — threat model and safeguards
- [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) — common issues
- [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) — adding extractors and running tests
- [`docs/PUBLISHING.md`](docs/PUBLISHING.md) — PyPI/TestPyPI release checklist
- [`examples/README.md`](examples/README.md) — sample file catalogue
- [`omnitrace_toolkit/plugins/README.md`](omnitrace_toolkit/plugins/README.md) — plugin quick reference

---

## Acknowledgements

OmniTrace builds on excellent open-source work:

- [Pillow](https://python-pillow.org/) and [pillow-heif](https://github.com/bigcat88/pillow_heif)
- [PyMuPDF](https://pymupdf.readthedocs.io/), [python-docx](https://python-docx.readthedocs.io/), [python-pptx](https://python-pptx.readthedocs.io/)
- [openpyxl](https://openpyxl.readthedocs.io/), [xlrd](https://xlrd.readthedocs.io/), [odfpy](https://github.com/eea/odfpy)
- [BeautifulSoup](https://www.crummy.com/software/BeautifulSoup/), [requests](https://requests.readthedocs.io/)
- [FFmpeg / FFprobe](https://ffmpeg.org/), [Tesseract OCR](https://github.com/tesseract-ocr/tesseract), [Mutagen](https://mutagen.readthedocs.io/)
- [rarfile](https://github.com/markokr/rarfile), [defusedxml](https://github.com/tiran/defusedxml), [charset-normalizer](https://github.com/jawah/charset_normalizer)
- [Rich](https://rich.readthedocs.io/), [Typer](https://typer.tiangolo.com/), [Pydantic](https://docs.pydantic.dev/)

---

```text
OMNITRACE
Universal Data Intelligence Toolkit

Version: 1.0.0
Creator: @explorefaith

GitHub: github.com/explorefaith
Instagram: instagram.com/explorefaith

Explore. Extract. Understand.
```
