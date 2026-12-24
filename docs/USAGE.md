# OmniTrace Usage Guide

## Starting OmniTrace

Install the package with `python -m pip install omnitrace-toolkit` (import name `omnitrace_toolkit`). In a repository checkout, `python main.py` is equivalent to `omnitrace-toolkit`.

```bash
# Interactive interface
omnitrace-toolkit        # or: python main.py / python -m omnitrace_toolkit

# Direct commands
omnitrace-toolkit --version
omnitrace-toolkit --help
omnitrace-toolkit doctor
omnitrace-toolkit about
```

Global options (`--no-color`, `--theme NAME`, `--verbose`) go **before** the subcommand:

```bash
python main.py --no-color scan examples/sample_image.jpg
python main.py --theme dark scan examples/sample_image.jpg
```

## Interactive walkthrough

### Dashboard
Shows version, active theme, ready extractor modules, workflow count, plugin status, OCR/FFmpeg/transcription availability and privacy posture. Quick actions: scan a file, view dependency status, open About.

### Universal Extractor
- **Auto-detect & analyse** — runs every routed extractor + plugin + hashes + timestamps.
- **Run a workflow** — choose any built-in or custom workflow.
- **Custom step pipeline** — enter steps such as `exif, gps, ocr, timestamp, hash, report` or `*` for everything.
- **Analyse a public URL** — asks for explicit authorization before one GET request.

### Image Intelligence
- Full image intelligence (with OCR)
- Metadata only (no OCR)
- OCR focus
- Custom steps
- GPS & map links
- Visual scene description (optional local AI; unavailable unless `transformers` + `torch` + local model exist)

After extraction:
1. Save reports (JSON/CSV/TXT/HTML)
2. Inspect a structured section as JSON
3. Export extracted text to a file
4. Show the full summary again
5. Show GPS/map links

### Document Intelligence / Spreadsheet Intelligence
- Full document analysis (PDF scanned-page OCR when enabled)
- Text & structure without OCR
- Quick metadata
- Spreadsheet Intelligence submenu: full analysis, quick metadata, custom steps, export sheets to CSV/JSON
- PDF embedded attachment extraction (safe, never overwrites)
- Custom steps

### Audio & Video Analysis
- Audio analysis
- Audio transcription (optional; asks for local model/language; unavailable if no engine)
- Video analysis
- Video + frame extraction
- Frames only
- Custom steps

### Archive Explorer
- Inspect archive (read-only)
- Safe extract (requires confirmation; destination must be new/empty)
- Inspect a specific archive member
- Custom steps

### Web Data Extractor
- Local HTML analysis (no network)
- Fetch & analyse public URL (confirmation required; no credentials/cookies)
- Custom steps

### Database Explorer
- SQLite analysis (snapshot copy)
- JSON/JSONL analysis
- XML analysis (DTD/ENTITY refused)
- Custom steps

### Digital Forensics
- File signature & extension mismatch
- Hash & verify integrity
- Duplicate finder (exact SHA-256 + perceptual image dHash)
- Timestamp triage
- Full provenance analysis
- Coordinate parser
- Batch metadata triage

### Batch Processing
Prompts for input paths, recursion, archive expansion, worker threads, optional workflow, OCR setting. Shows a progress bar and per-item summary; offers report generation and inspection of individual results.

### Metadata Comparison
Analyses both files with the same engine/options and shows metadata changes, one-sided fields, GPS differences, timestamp differences, changed sections, text/OCR similarity. Optionally saves comparison JSON.

### Hash & Integrity Tools
Hash files/directories, verify against an expected digest, or compare two files.

### Workflow Manager
List, run, create, show and delete workflows. Running a workflow writes reports and shows per-step status.

### Report Generator
- From a file
- From a directory (batch + per-file reports + batch summary)
- Re-render from an existing OmniTrace JSON report

### Plugin Manager
List, reload, enable/disable, create template, show directories.

### Theme & Appearance
List, switch, preview, customize/create, toggle no-color, delete custom themes.

### Settings
View effective config, change a dotted key (persisted), dependency check, show config paths, reset user settings.

### About OmniTrace
Branded version/creator/license/acknowledgements screen.

## CLI examples

### Analyze files

```bash
python main.py scan examples/sample_image.jpg --format json,html --output ./reports
python main.py image examples/sample_image.jpg --no-ocr
python main.py metadata examples/sample_document.pdf
python main.py document examples/sample_document.docx --no-ocr
python main.py spreadsheet examples/sample_spreadsheet.xlsx --export ./sheets
python main.py audio examples/sample_audio.mp3
python main.py video examples/sample_video.mp4
python main.py archive examples/sample_archive.zip
python main.py database examples/sample_database.sqlite
```

`--print-json` emits a pure JSON result on stdout (no progress or summary), suitable for pipelines. Report paths, if requested, go to stderr.

```bash
python main.py scan examples/sample_image.jpg --no-ocr --print-json | jq '.metadata.camera_model'
```

### Custom step pipeline

```bash
python main.py scan examples/sample_image.jpg --extractors "exif, gps, timestamp, hash" --no-ocr --print-json
```

Use either `--workflow` or `--extractors`, not both.

### Batch

```bash
python main.py batch ./examples --format json,csv,txt,html --output ./reports --workers 4
python main.py batch ./examples/sample_archive.zip --expand-archives --no-reports
python main.py batch ./folder --ext jpg,png --exclude "*.tmp" --no-ocr
```

Exit code is `1` when no file succeeded (or report generation failed), `0` when at least one succeeded; per-file failures are always isolated.

### Hashing and verification

```bash
python main.py hash examples/sample_archive.zip
python main.py hash examples/sample_archive.zip --algorithms sha256,sha512 --print-json
python main.py hash examples/sample_archive.zip --verify <hex>
python main.py hash examples/sample_archive.zip --verify <hex> --algorithm sha256
```

### Comparison

```bash
python main.py compare examples/sample_data.json examples/sample_data.xml
python main.py compare a.jpg b.jpg --ocr --output-json comparison.json
```

### Reports

```bash
python main.py report examples/sample_image.jpg examples/sample_document.pdf \
  --format json,csv,txt,html --output ./reports

# Re-render an existing result JSON (no re-extraction)
python main.py report ./reports/omnitrace_sample_image_jpg_....json --format html --output ./html
```

### URL analysis

```bash
python main.py web https://example.com/page.html --yes --format html --output ./reports

# Trusted local testing only (private/loopback addresses are blocked by default)
python main.py web http://127.0.0.1:8000/page.html --yes --allow-private
```

Without `--yes`, an interactive terminal prompts for confirmation; non-interactive shells exit with code 2.

### Workflows

```bash
python main.py workflow list
python main.py workflow run image_full examples/sample_image.jpg --output ./reports --no-ocr
python main.py workflow create my_pipe --steps "exif -> gps -> timestamp -> hash -> json_report" --categories image
python main.py workflow show my_pipe
python main.py workflow delete my_pipe --yes
```

### Plugins

```bash
python main.py plugins list
python main.py plugins disable sidecar_notes
python main.py plugins enable sidecar_notes
python main.py plugins template custom_plugin.py
```

### Themes

```bash
python main.py themes
python main.py themes --preview dark
python main.py themes --set dark
python main.py --no-color themes
```

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | Analysis/verification/report failure, mismatch, or no batch successes |
| 2 | Invalid arguments, invalid theme, category mismatch, missing authorization |

## Configuration keys (common)

| Key | Default | Notes |
|---|---|---|
| `extraction.ocr_enabled` | `true` | Global OCR default |
| `extraction.max_file_size_mb` | `512` | Engine file-size guard |
| `extraction.hash_algorithms` | `["sha256","sha1","md5"]` | Default hash set |
| `extraction.pdf_ocr_max_pages` | `8` | OCR cap for scanned PDF pages |
| `ocr.language` | `eng` | Tesseract language(s) |
| `ocr.tesseract_cmd` | `""` | Explicit binary path |
| `ffmpeg.ffmpeg_cmd` / `ffprobe_cmd` | `""` | Explicit binary paths |
| `archive.max_entries` | `10000` | Archive listing/extraction cap |
| `archive.max_total_uncompressed_mb` | `512` | Archive expansion cap |
| `archive.max_compression_ratio` | `100` | Bomb indicator threshold |
| `web.allow_private_addresses` | `false` | Keep false unless trusted local testing |
| `web.timeout_seconds` / `max_response_mb` | `15` / `5` | Fetch limits |
| `appearance.theme` | `classic` | Active theme |
| `reporting.default_output_dir` | `reports_output` | Relative to cwd unless absolute |

Edit via **Settings → Change a setting** or directly in `~/.config/omnitrace/settings.toml`.
