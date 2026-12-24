# OmniTrace Sample Files

All files in this directory are **synthesized locally** for demonstration and testing. They contain no real personal data and no real location: GPS coordinates `34.0583333, -118.25` are a synthetic sample location.

Regenerate everything:

```bash
python scripts/generate_examples.py --force
```

## Catalogue

| File | Exercises |
|---|---|
| `sample_image.jpg` | EXIF camera/lens/exposure, GPS + altitude + GPS UTC time, XMP (title, creator, keywords, rating, location), IPTC IIM (by-line, caption, credit, copyright), embedded 300 DPI, visible text for OCR (`alice@example.com`, URL, phone) |
| `sample_document.pdf` | PDF metadata, 2 pages, headings, outline, link, bordered table, embedded attachment `sample_attachment.txt` |
| `sample_document.docx` | DOCX core properties, headings, paragraphs, table, hyperlink, header/footer |
| `sample_presentation.pptx` | PPTX core properties, 3 slides, titles, bullets, speaker notes, table |
| `sample_spreadsheet.xlsx` | 3 sheets, hidden sheet, values, formulas (`=B2*C2`, `=SUM(...)`), workbook metadata |
| `sample_workbook.ods` | ODS metadata, sheet, values, OpenFormula formula with cached value |
| `sample_data.csv` | CSV delimiter/header detection, field statistics, email entities |
| `sample_notes.md` | Markdown front matter, headings, links, pipe table |
| `sample_plain.txt` | Plain text stats, email/URL entities, sidecar plugin target |
| `sample_audio.mp3` | MP3 tags (title/artist/album/date/genre/comment/creation_time), duration, bitrate, channels, sample rate |
| `sample_video.mp4` | MP4 video+audio streams, resolution, frame rate, tags, creation time, sidecar subtitles |
| `sample_video.srt` | Sidecar SRT subtitle parsing |
| `sample_archive.zip` | ZIP listing/tree, archive comment, nested ZIP detection |
| `sample_archive.tar.gz` | Gzip-compressed TAR inspection |
| `sample_page.html` | Title/description/author/keywords, Open Graph, Twitter Card, canonical URL, JSON-LD, headings, links (contact/external/relative/fragment), image, table, form |
| `sample_data.json` | JSON structure, top-level metadata fields, tabular `records` preview |
| `sample_events.jsonl` | JSON Lines parsing and tabular preview |
| `sample_data.xml` | XML namespaces, structure, metadata fields, links |
| `sample_database.sqlite` | SQLite schema, 2 tables, view, index, rows, integrity check, snapshot-copy immutability |

## Quick commands

```bash
python main.py --no-color scan examples/sample_image.jpg --format json,html --output ./reports
python main.py --no-color document examples/sample_document.pdf --no-ocr
python main.py --no-color spreadsheet examples/sample_spreadsheet.xlsx --export ./sheets
python main.py --no-color batch examples --no-ocr --format json --output ./reports
python main.py --no-color compare examples/sample_data.json examples/sample_data.xml
```

## Try the sidecar plugin

```bash
cp examples/sample_plain.txt /tmp/demo.txt
printf 'Analyst note: verify this sample with a second examiner.\n' > /tmp/demo.notes.txt
python main.py --no-color scan /tmp/demo.txt --no-ocr
```

The result includes section `sidecar_notes` and metadata `external_notes` with provenance `external`.
