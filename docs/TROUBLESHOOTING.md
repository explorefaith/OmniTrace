# Troubleshooting

## Installation and startup

### `ModuleNotFoundError: No module named 'rich'` (or typer, pydantic, etc.)
You are not running inside the environment where dependencies were installed.

```bash
# Linux/macOS
source .venv/bin/activate
python -m pip install omnitrace-toolkit    # or: python -m pip install -e .

# Windows PowerShell
.venv\Scripts\activate
python -m pip install omnitrace-toolkit    # or: python -m pip install -e .
```

Or run directly with the venv interpreter:

```bash
.venv/bin/omnitrace-toolkit
# Windows: .venv\Scripts\python.exe main.py
```

### Python version too old
OmniTrace requires Python 3.11+ (uses `tomllib`, modern typing). Check with `python --version`.

### `pip` missing
Create the virtual environment first (`python3 -m venv .venv`); `ensurepip` provides pip inside it.

### A dependency fails to build on Linux
Install build prerequisites for your distro (e.g. `python3-dev`, `build-essential`, `libjpeg-dev`, `zlib1g-dev`, `libffi-dev`). Prefer Python 3.11–3.14 with wheels available for Pillow/PyMuPDF.

## Optional features

### OCR unavailable / `tesseract executable not found`
- Install Tesseract: `sudo pacman -S tesseract tesseract-data-eng` (Arch), `sudo apt install tesseract-ocr tesseract-ocr-eng` (Debian/Ubuntu), `winget install UB-Mannheim.TesseractOCR` (Windows).
- Ensure `tesseract --version` works in the same shell.
- Or set the absolute path: `omnitrace-toolkit` → Settings → Change a setting → `ocr.tesseract_cmd = /full/path/to/tesseract`.
- Non-English text needs the corresponding Tesseract language pack; set `ocr.language` (e.g. `deu`, `fra`, or `eng+deu`).
- OCR on very large images is downscaled to `extraction.image_ocr_max_dimension` (default 2600).

### PDF scanned pages are not OCR'd
- OCR must be enabled (`extraction.ocr_enabled=true` and not `--no-ocr`).
- Only image-only pages with embedded images are OCR'd, up to `extraction.pdf_ocr_max_pages` (default 8).
- Check warnings for the OCR engine error.

### Audio/video features unavailable
- Install FFmpeg and FFprobe and verify `ffmpeg -version` / `ffprobe -version`.
- If they are not on PATH, set `ffmpeg.ffmpeg_cmd` and `ffmpeg.ffprobe_cmd` to absolute paths.

### RAR inspection unavailable
- Requires the `rarfile` Python package **and** an `unrar`-compatible executable (`unrar`, `unar`, `bsdtar`, `7z`, `7zz`).
- On Debian/Ubuntu the `unrar-free` package may not support all RAR versions; install nonfree `unrar` or use `bsdtar`/`7z` if available.
- Check `omnitrace-toolkit doctor`.

### 7-Zip / ISO files are not parsed
Detected but intentionally unsupported in this build. OmniTrace still computes hashes and filesystem facts. Extract them with `7z`/mount tools first, then analyse the extracted files.

### Legacy `.doc` / `.ppt`
Install `antiword` / `catppt`. Without them the extractor is reported as unavailable; hashes and timestamps are still computed.

### Transcription unavailable
- Install optional engine: `python -m pip install faster-whisper` (or `openai-whisper` / `whisper` CLI).
- Models are loaded/downloaded locally by that engine on first use. OmniTrace never fabricates a transcript.
- Transcription can take minutes; `transcription.timeout_seconds` defaults to 1800.

### Scene description unavailable
- Optional: requires `transformers` and `torch` plus locally cached image-captioning model weights.
- OmniTrace defaults to `local_files_only=True` and does not download models automatically.
- Pre-cache a model (e.g. `Salesforce/blip-image-captioning-base`) with your Hugging Face tooling, or explicitly set `image_scene_local_only=false` in runtime options if you consent to a download.
- Output is always marked `inferred` / AI-generated and must not be treated as ground truth.

## Web fetching

### "Target resolved to a non-public address"
Private/loopback targets are blocked by default. For trusted local testing:

```bash
omnitrace-toolkit web http://127.0.0.1:8000/page.html --yes --allow-private
```

or set `web.allow_private_addresses=true` in settings.

### "External fetching in non-interactive mode requires --yes"
Add `--yes` after you have confirmed you are authorized to fetch the URL. In a terminal without `--yes`, OmniTrace prompts for confirmation.

### HTTP 403 / 401 / 429
OmniTrace does not bypass access controls, logins, paywalls, or rate limits. Use an authorized source you control; respect `Retry-After`.

### Unsupported content type
Only text/HTML/XML/JSON pages are accepted. Binary downloads (images, PDFs, executables) are refused; download them yourself if authorized and analyse the local file.

## Extraction quality

### Missing fields
OmniTrace reports absent expected fields in `missing_fields` and in reports rather than inventing values. For images, GPS/camera fields are only present if embedded; for screenshots they are commonly absent.

### GPS not found
Check the `gps` extractor section. EXIF GPS is used first, then XMP GPS fallback. If neither exists, no location is generated.

### DOCX page count missing
Page count for DOCX depends on the optional `docProps/app.xml` statistics written by the authoring application. Word does not always store an accurate page count.

### PDF tables not detected
PyMuPDF's table detection works best on bordered/grid tables. Borderless or complex layouts may be missed; extracted text still contains the content.

### Legacy XLS formulas missing
The `xlrd` backend exposes cached values only, not formula expressions. Convert to XLSX for formula extraction.

### OCR confidence low
Use a higher-resolution image, crop to the text region, or adjust `ocr.psm`. OmniTrace warns when mean confidence is low; verify text visually.

## Terminal / UI

### Colors are wrong or unreadable
Use `omnitrace-toolkit --no-color ...` or `omnitrace-toolkit themes --set classic`. Themes are stored in `~/.config/omnitrace/settings.toml`.

### Tables truncate long values
Rich tables wrap or truncate long digests/paths in narrow terminals. Widen the terminal, use `--print-json`, or inspect the generated JSON/TXT/HTML reports which contain full values.

### Interactive menu misbehaves when piped
The interactive UI is intended for a real terminal. For automation use the CLI commands and `--print-json`.

## Configuration and state

### Where are my settings/themes/workflows/plugins?
- User settings: `~/.config/omnitrace/settings.toml`
- User themes: `~/.config/omnitrace/themes/`
- User workflows: `~/.config/omnitrace/workflows.toml`
- User plugins: `~/.config/omnitrace/plugins/`
- Override base directory with `OMNITRACE_CONFIG_DIR` or `XDG_CONFIG_HOME`.

### Reset user settings
Interactive: **Settings → Reset user settings**. CLI:

```bash
rm ~/.config/omnitrace/settings.toml
```

### Plugin fails to load
`omnitrace-toolkit plugins list` displays the exact error. Common causes: missing `get_extractors()`, invalid category, exception during import, or name conflict with a built-in extractor (conflicting plugins are skipped).

## Diagnostics

```bash
omnitrace-toolkit --version
omnitrace-toolkit doctor
python -m pytest
omnitrace-toolkit --verbose scan examples/sample_image.jpg
```

When reporting an issue, include the command, OmniTrace version, OS/Python version, and the relevant warning/error text. Do not include sensitive file contents.
