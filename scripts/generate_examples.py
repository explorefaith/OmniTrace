#!/usr/bin/env python3
"""Generate a complete, realistic set of sample files for OmniTrace demos and tests.

Usage:
    python scripts/generate_examples.py [--output examples] [--force]

All files are synthesized locally from scratch. No network access is required.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tarfile
import wave
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FONT_CANDIDATES = (
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial.ttf",
    "C:/Windows/Fonts/arial.ttf",
)


def _font(size: int):
    from PIL import ImageFont

    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _jpeg_segment(marker: int, payload: bytes) -> bytes:
    return b"\xff" + bytes([marker]) + struct.pack(">H", len(payload) + 2) + payload


def _iptc_iim(datasets: list[tuple[int, int, bytes]]) -> bytes:
    chunks = []
    for record, dataset, value in datasets:
        if len(value) > 0x7FFF:
            continue
        chunks.append(b"\x1c" + bytes([record, dataset]) + struct.pack(">H", len(value)) + value)
    return b"".join(chunks)


def _make_image(target: Path) -> None:
    from PIL import Image, ImageDraw

    width, height = 1000, 640
    image = Image.new("RGB", (width, height), (14, 24, 44))
    draw = ImageDraw.Draw(image)
    # Subtle gradient bands.
    for y in range(height):
        shade = 20 + int(40 * y / height)
        draw.line([(0, y), (width, y)], fill=(10 + shade // 4, 24 + shade // 3, 48 + shade // 2))
    draw.rectangle([(40, 40), (width - 40, height - 40)], outline=(56, 189, 248), width=3)
    draw.text((80, 90), "OMNITRACE SAMPLE IMAGE", font=_font(44), fill=(248, 250, 252))
    draw.text((80, 170), "Explore. Extract. Understand.", font=_font(28), fill=(125, 211, 252))
    draw.text((80, 260), "Contact: alice@example.com", font=_font(30), fill=(226, 232, 240))
    draw.text((80, 320), "Web: https://example.com/omnitrace", font=_font(30), fill=(226, 232, 240))
    draw.text((80, 380), "Phone: +1 555 010 2030", font=_font(30), fill=(226, 232, 240))
    draw.text((80, 470), "Sample photo for metadata extraction", font=_font(24), fill=(148, 163, 184))
    draw.rectangle([(80, 520), (920, 560)], fill=(30, 64, 175))
    draw.text((96, 528), "LOCAL TEST ASSET - NOT A REAL LOCATION", font=_font(20), fill=(219, 234, 254))

    exif = Image.Exif()
    exif[0x010F] = "OmniTrace Labs"          # Make
    exif[0x0110] = "OT-Cam X1"               # Model
    exif[0x0131] = "OmniTrace Sample Generator 1.0"
    exif[0x013B] = "Alice Example"
    exif[0x8298] = "Copyright 2024 OmniTrace Sample"
    exif[0x0112] = 1
    exif[0x0132] = "2024:05:17 14:22:10"
    exif[0x8769] = {
        0x9003: "2024:05:17 14:22:10",   # DateTimeOriginal
        0x9004: "2024:05:17 14:22:10",   # DateTimeDigitized
        0x9011: "+00:00",                # OffsetTimeOriginal
        0x829A: 0.008,                   # ExposureTime (1/125)
        0x829D: 2.8,                     # FNumber
        0x8827: 200,                     # ISO
        0x920A: 50.0,                    # FocalLength
        0x9209: 16,                      # Flash (off, compulsory)
        0x9207: 5,                       # MeteringMode
        0x8822: 2,                       # ExposureProgram
        0xA402: 0,                       # ExposureMode auto
        0xA403: 0,                       # WhiteBalance auto
        0xA434: "OmniTrace 50mm f/2.8 Sample Lens",
        0xA433: "OmniTrace Labs",
        0xA431: "OTBODY-000001",
        0xA435: "OTLENS-000001",
        0xA420: "0123456789ABCDEF0123456789ABCDEF",
    }
    exif[0x8825] = {
        1: "N",
        2: (34.0, 3.0, 30.0),
        3: "W",
        4: (118.0, 15.0, 0.0),
        5: b"\x00",
        6: 123.4,
        7: (14.0, 22.0, 10.0),
        29: "2024:05:17",
        31: 12.5,
        12: "K",
        17: 90.0,
        16: "T",
    }
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=92, exif=exif, dpi=(300, 300))
    jpeg = buffer.getvalue()

    xmp = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="OmniTrace Sample">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"
    xmlns:Iptc4xmpCore="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/">
   <dc:title><rdf:Alt><rdf:li xml:lang="x-default">OmniTrace Sample Image</rdf:li></rdf:Alt></dc:title>
   <dc:creator><rdf:Seq><rdf:li>Alice Example</rdf:li></rdf:Seq></dc:creator>
   <dc:description><rdf:Alt><rdf:li xml:lang="x-default">Synthetic sample image used to exercise EXIF, XMP, IPTC, GPS and OCR extraction.</rdf:li></rdf:Alt></dc:description>
   <dc:subject><rdf:Bag><rdf:li>forensics</rdf:li><rdf:li>sample</rdf:li><rdf:li>metadata</rdf:li></rdf:Bag></dc:subject>
   <xmp:CreatorTool>OmniTrace Sample Generator 1.0</xmp:CreatorTool>
   <xmp:CreateDate>2024-05-17T14:22:10Z</xmp:CreateDate>
   <xmp:ModifyDate>2024-05-18T09:00:00Z</xmp:ModifyDate>
   <xmp:Rating>5</xmp:Rating>
   <photoshop:Headline>OmniTrace Sample Image</photoshop:Headline>
   <photoshop:Credit>OmniTrace Labs</photoshop:Credit>
   <photoshop:Source>Generated locally</photoshop:Source>
   <Iptc4xmpCore:Location>Sample City</Iptc4xmpCore:Location>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>""".encode("utf-8")
    xmp_payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp

    iim = _iptc_iim(
        [
            (1, 90, b"\x1b%G"),
            (2, 0, b"\x00\x04"),
            (2, 5, b"OmniTrace Sample Image"),
            (2, 25, b"forensics"),
            (2, 25, b"sample"),
            (2, 25, b"metadata"),
            (2, 55, b"20240517"),
            (2, 60, b"142210+0000"),
            (2, 65, b"OmniTrace Sample Generator"),
            (2, 70, b"1.0"),
            (2, 80, b"Alice Example"),
            (2, 85, b"Sample Creator"),
            (2, 90, b"Sample City"),
            (2, 95, b"Sample State"),
            (2, 101, b"Sample Country"),
            (2, 105, b"OmniTrace Sample Image"),
            (2, 110, b"OmniTrace Labs"),
            (2, 115, b"Local synthetic asset"),
            (2, 116, b"Copyright 2024 OmniTrace Sample"),
            (2, 120, b"Synthetic sample image used to exercise metadata and OCR extraction."),
            (2, 122, b"Sample Editor"),
        ]
    )
    irb = b"8BIM" + struct.pack(">H", 0x0404) + b"\x00\x00" + struct.pack(">I", len(iim)) + iim + (b"\x00" if len(iim) % 2 else b"")
    iptc_payload = b"Photoshop 3.0\x00" + irb

    # Insert metadata segments immediately after SOI (before JFIF APP0 is fine too;
    # keeping APP0 first preserves maximum compatibility, so insert after APP0).
    if jpeg[:4] == b"\xff\xd8\xff\xe0":
        app0_len = struct.unpack(">H", jpeg[4:6])[0]
        insert_at = 4 + app0_len
    else:
        insert_at = 2
    segments = _jpeg_segment(0xE1, xmp_payload) + _jpeg_segment(0xED, iptc_payload)
    jpeg = jpeg[:insert_at] + segments + jpeg[insert_at:]
    target.write_bytes(jpeg)


def _make_pdf(target: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((56, 72), "OmniTrace Sample Report", fontsize=24, fontname="helv")
    page.insert_text((56, 104), "A synthetic PDF used for document intelligence tests.", fontsize=11)
    page.insert_text((56, 142), "1. Overview", fontsize=16)
    page.insert_text((56, 166), "This PDF contains headings, links, a simple table, embedded text and metadata.", fontsize=10)
    page.insert_text((56, 182), "Contact: docs@example.com  |  https://example.com/docs", fontsize=10)
    # A simple bordered table so PyMuPDF find_tables can detect it.
    x0, y0 = 56, 220
    col_w, row_h = 160, 24
    rows = [["Name", "Role", "Score"], ["Alice", "Analyst", "98"], ["Bob", "Reviewer", "87"]]
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            rect = pymupdf.Rect(x0 + c * col_w, y0 + r * row_h, x0 + (c + 1) * col_w, y0 + (r + 1) * row_h)
            page.draw_rect(rect, color=(0.2, 0.2, 0.2), width=0.8)
            page.insert_text((rect.x0 + 5, rect.y0 + 16), value, fontsize=10)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(56, 188, 260, 204), "uri": "https://example.com/docs"})
    page.insert_text((56, 340), "2. Conclusion", fontsize=16)
    page.insert_text((56, 364), "The sample demonstrates metadata, text, headings, links and table extraction.", fontsize=10)

    page2 = doc.new_page(width=595, height=842)
    page2.insert_text((56, 72), "Appendix: Page Two", fontsize=20)
    page2.insert_text((56, 110), "Second page text confirms multi-page extraction and page counts.", fontsize=10)

    doc.set_metadata(
        {
            "title": "OmniTrace Sample Report",
            "author": "Alice Example",
            "subject": "Synthetic document intelligence sample",
            "keywords": "omnitrace, sample, pdf, metadata",
            "creator": "OmniTrace Sample Generator",
            "producer": "PyMuPDF",
            "creationDate": "D:20240517142210Z",
            "modDate": "D:20240518100000Z",
        }
    )
    try:
        doc.set_toc([[1, "OmniTrace Sample Report", 1], [2, "1. Overview", 1], [2, "2. Conclusion", 1], [2, "Appendix: Page Two", 2]])
    except Exception:
        pass
    try:
        doc.embfile_add("sample_attachment.txt", b"OmniTrace embedded attachment sample.\n", filename="sample_attachment.txt", desc="Sample embedded attachment")
    except Exception:
        pass
    doc.save(target, garbage=3, deflate=True)
    doc.close()


def _make_docx(target: Path) -> None:
    import docx
    from docx.oxml.shared import OxmlElement, qn

    document = docx.Document()
    props = document.core_properties
    props.title = "OmniTrace Sample Document"
    props.author = "Bob Example"
    props.subject = "Synthetic DOCX sample"
    props.keywords = "omnitrace; sample; docx; metadata"
    props.comments = "Generated for OmniTrace tests"
    props.category = "Sample"
    props.created = dt.datetime(2024, 5, 17, 9, 30, 0, tzinfo=dt.timezone.utc)
    props.modified = dt.datetime(2024, 5, 18, 10, 15, 0, tzinfo=dt.timezone.utc)
    props.last_modified_by = "Bob Example"
    props.revision = 2
    document.add_heading("OmniTrace Sample Document", level=0)
    document.add_paragraph("This DOCX file exercises metadata, headings, paragraphs, tables and hyperlinks.")
    document.add_heading("Findings", level=1)
    document.add_paragraph("The extraction engine reports structured headings and paragraph text.")
    document.add_heading("Evidence Table", level=2)
    table = document.add_table(rows=3, cols=3)
    table.style = "Table Grid"
    values = [["Item", "Category", "Value"], ["Alpha", "Metadata", "42"], ["Beta", "Integrity", "SHA-256"]]
    for r, row in enumerate(values):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    paragraph = document.add_paragraph("Reference: ")
    rel_id = paragraph.part.relate_to(
        "https://example.com/omnitrace",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), rel_id)
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "OmniTrace documentation"
    run.append(text)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)
    section = document.sections[0]
    section.header.paragraphs[0].text = "OmniTrace Sample Header"
    section.footer.paragraphs[0].text = "Synthetic test document — not confidential"
    document.save(target)


def _make_pptx(target: Path) -> None:
    import pptx

    prs = pptx.Presentation()
    props = prs.core_properties
    props.title = "OmniTrace Sample Deck"
    props.author = "Carol Example"
    props.subject = "Synthetic PPTX sample"
    props.keywords = "omnitrace, sample, pptx"
    props.comments = "Generated for OmniTrace tests"
    props.created = dt.datetime(2024, 5, 17, 11, 0, 0, tzinfo=dt.timezone.utc)
    props.modified = dt.datetime(2024, 5, 18, 12, 0, 0, tzinfo=dt.timezone.utc)

    slide1 = prs.slides.add_slide(prs.slide_layouts[0])
    slide1.shapes.title.text = "OmniTrace Sample Deck"
    slide1.placeholders[1].text = "Explore. Extract. Understand."
    slide1.notes_slide.notes_text_frame.text = "Speaker notes for the title slide."

    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "Capabilities"
    body = slide2.placeholders[1].text_frame
    body.text = "Metadata extraction"
    for line in ("OCR text intelligence", "Hash and integrity checks", "Unified JSON/HTML reporting"):
        paragraph = body.add_paragraph()
        paragraph.text = line
        paragraph.level = 0
    slide2.notes_slide.notes_text_frame.text = "Mention the plugin system and workflow manager."

    slide3 = prs.slides.add_slide(prs.slide_layouts[5])
    slide3.shapes.title.text = "Sample Table"
    rows, cols = 3, 3
    table_shape = slide3.shapes.add_table(rows, cols, pptx.util.Inches(1), pptx.util.Inches(2), pptx.util.Inches(8), pptx.util.Inches(2))
    table = table_shape.table
    data = [["Module", "Input", "Output"], ["Image", "JPEG", "EXIF/GPS"], ["Document", "PDF", "Text/Tables"]]
    for r, row in enumerate(data):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    prs.save(target)


def _make_xlsx(target: Path) -> None:
    import openpyxl
    from openpyxl.styles import Font

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws["A1"] = "Region"
    ws["B1"] = "Units"
    ws["C1"] = "Price"
    ws["D1"] = "Revenue"
    for cell in ws[1]:
        cell.font = Font(bold=True)
    data = [("North", 10, 12.5), ("South", 7, 15.0), ("East", 14, 9.75)]
    for row_index, (region, units, price) in enumerate(data, start=2):
        ws.cell(row=row_index, column=1, value=region)
        ws.cell(row=row_index, column=2, value=units)
        ws.cell(row=row_index, column=3, value=price)
        ws.cell(row=row_index, column=4, value=f"=B{row_index}*C{row_index}")
    ws["A6"] = "Total"
    ws["B6"] = "=SUM(B2:B4)"
    ws["D6"] = "=SUM(D2:D4)"
    ws.freeze_panes = "A2"

    hidden = wb.create_sheet("InternalNotes")
    hidden["A1"] = "Hidden sheet sample"
    hidden["A2"] = "This sheet is intentionally hidden for testing."
    hidden.sheet_state = "hidden"

    notes = wb.create_sheet("PublicNotes")
    notes["A1"] = "Notes"
    notes["A2"] = "Visible supporting sheet."

    props = wb.properties
    props.title = "OmniTrace Sample Workbook"
    props.creator = "Dave Example"
    props.subject = "Synthetic XLSX sample"
    props.description = "Workbook used to test sheet, formula, hidden-sheet and metadata extraction."
    props.keywords = "omnitrace, sample, xlsx, formulas"
    props.created = dt.datetime(2024, 5, 17, 8, 0, 0)
    props.modified = dt.datetime(2024, 5, 18, 8, 30, 0)
    wb.save(target)


def _make_ods(target: Path) -> None:
    from odf.opendocument import OpenDocumentSpreadsheet
    from odf.table import Table, TableCell, TableColumn, TableRow
    from odf.text import P

    doc = OpenDocumentSpreadsheet()
    table = Table(name="Inventory")
    table.addElement(TableColumn(numbercolumnsrepeated=3))
    rows = [["Item", "Quantity", "Unit Price"], ["Sensor", 12, 4.5], ["Cable", 30, 1.25], ["Adapter", 5, 9.0]]
    for r_index, row in enumerate(rows):
        tr = TableRow()
        for c_index, value in enumerate(row):
            if r_index == 0:
                cell = TableCell(valuetype="string")
            elif c_index == 0:
                cell = TableCell(valuetype="string")
            else:
                cell = TableCell(valuetype="float", value=value)
            cell.addElement(P(text=str(value)))
            tr.addElement(cell)
        table.addElement(tr)
    # Add a formula row.
    tr = TableRow()
    c = TableCell(valuetype="string")
    c.addElement(P(text="Total Quantity"))
    tr.addElement(c)
    c = TableCell(valuetype="float", value=47, formula="of:=SUM([.B2:.B4])")
    c.addElement(P(text="47"))
    tr.addElement(c)
    c = TableCell(valuetype="string")
    tr.addElement(c)
    table.addElement(tr)
    doc.spreadsheet.addElement(table)
    doc.meta.addElement(__import__("odf.dc", fromlist=["Title"]).Title(text="OmniTrace Sample ODS"))
    doc.meta.addElement(__import__("odf.dc", fromlist=["Creator"]).Creator(text="Eve Example"))
    doc.save(target)


def _make_audio(target: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        completed = subprocess.run(
            [
                ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-metadata", "title=OmniTrace Tone", "-metadata", "artist=OmniTrace Sample",
                "-metadata", "album=Local Test Assets", "-metadata", "date=2024", "-metadata", "genre=Test",
                "-metadata", "comment=Synthetic audio asset", "-metadata", "creation_time=2024-05-17T14:22:10Z",
                "-c:a", "libmp3lame", "-b:a", "128k", "-y", str(target),
            ],
            capture_output=True,
            timeout=60,
            check=False,
        )
        if completed.returncode == 0 and target.exists() and target.stat().st_size > 0:
            return
    # Fallback: WAV (no descriptive tags).
    wav_target = target.with_suffix(".wav")
    with wave.open(str(wav_target), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        frames = bytearray()
        for i in range(8000):
            import math

            sample = int(3000 * math.sin(2 * math.pi * 440 * i / 8000))
            frames.extend(struct.pack("<h", sample))
        handle.writeframes(bytes(frames))


def _make_video(target: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return
    completed = subprocess.run(
        [
            ffmpeg, "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=15:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=2",
            "-shortest",
            "-metadata", "title=OmniTrace Sample Clip",
            "-metadata", "artist=OmniTrace Sample",
            "-metadata", "comment=Synthetic video asset",
            "-metadata", "creation_time=2024-05-17T14:22:10Z",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "64k",
            "-y", str(target),
        ],
        capture_output=True,
        timeout=90,
        check=False,
    )


def _make_archives(root: Path) -> None:
    zip_path = root / "sample_archive.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        info = zipfile.ZipInfo("docs/readme.txt", date_time=(2024, 5, 17, 14, 22, 10))
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, "OmniTrace sample archive readme.\n")
        info = zipfile.ZipInfo("data/records.json", date_time=(2024, 5, 17, 14, 22, 10))
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, json.dumps({"records": [{"id": 1, "name": "Alpha"}, {"id": 2, "name": "Beta"}]}, indent=2) + "\n")
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w", compression=zipfile.ZIP_DEFLATED) as nested:
            nested.writestr("nested/hello.txt", "Hello from a nested archive.\n")
        info = zipfile.ZipInfo("nested.zip", date_time=(2024, 5, 17, 14, 22, 10))
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, inner.getvalue())
        archive.comment = b"OmniTrace sample archive comment"
    tar_path = root / "sample_archive.tar.gz"
    with tarfile.open(tar_path, "w:gz") as archive:
        data = b"Hello from the sample TAR archive.\n"
        info = tarfile.TarInfo("sample/readme.txt")
        info.size = len(data)
        info.mtime = 1715955730
        info.mode = 0o644
        archive.addfile(info, io.BytesIO(data))


def _make_web_and_data(root: Path) -> None:
    (root / "sample_page.html").write_text(
        """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>OmniTrace Sample Page</title>
  <meta name="description" content="A synthetic HTML page for testing web metadata extraction.">
  <meta name="author" content="OmniTrace Sample">
  <meta name="keywords" content="omnitrace, sample, html, metadata">
  <meta property="og:title" content="OmniTrace Sample Page">
  <meta property="og:description" content="Open Graph description for the sample page.">
  <meta property="og:type" content="website">
  <meta property="og:image" content="https://example.com/sample-image.jpg">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="canonical" href="https://example.com/sample">
  <script type="application/ld+json">{"@context":"https://schema.org","@type":"WebPage","name":"OmniTrace Sample Page"}</script>
</head>
<body>
  <h1>OmniTrace Sample Page</h1>
  <p>This page contains headings, links, images and a table for extraction tests.</p>
  <p>Contact <a href="mailto:hello@example.com">hello@example.com</a> or visit <a href="https://example.com/docs">the documentation</a>.</p>
  <p><a href="/relative/path">Relative link</a> and <a href="#section">fragment link</a>.</p>
  <img src="images/sample.png" alt="Sample image" width="320" height="200">
  <table>
    <caption>Sample metrics</caption>
    <thead><tr><th>Metric</th><th>Value</th></tr></thead>
    <tbody><tr><td>Extractors</td><td>30+</td></tr><tr><td>Reports</td><td>4</td></tr></tbody>
  </table>
  <form action="/subscribe" method="post">
    <input type="email" name="email" required>
    <button type="submit">Subscribe</button>
  </form>
</body>
</html>
""",
        encoding="utf-8",
    )
    (root / "sample_notes.md").write_text(
        """---
title: OmniTrace Sample Notes
author: Alice Example
date: 2024-05-17
tags: [omnitrace, markdown, sample]
---

# OmniTrace Sample Notes

This Markdown document exercises heading, link and table extraction.

## Links

- [OmniTrace site](https://example.com/omnitrace)
- [Local docs](docs/README.md)

## Sample Table

| Module | Purpose | Status |
|--------|---------|--------|
| Image | EXIF and OCR | Ready |
| Document | Text and tables | Ready |
| Archive | Safe inspection | Ready |

> Explore. Extract. Understand.
""",
        encoding="utf-8",
    )
    (root / "sample_plain.txt").write_text(
        "OmniTrace plain text sample.\n\nLine two contains an email address: alice@example.com and a URL: https://example.com/omnitrace\n\nLine four closes the sample.\n",
        encoding="utf-8",
    )
    (root / "sample_data.csv").write_text(
        "id,name,email,score\n1,Alice,alice@example.com,98\n2,Bob,bob@example.com,87\n3,Carol,carol@example.com,91\n",
        encoding="utf-8",
    )
    (root / "sample_data.json").write_text(
        json.dumps(
            {
                "title": "OmniTrace Sample JSON",
                "author": "Alice Example",
                "created": "2024-05-17T14:22:10Z",
                "description": "Synthetic JSON data for structure and table extraction.",
                "records": [
                    {"id": 1, "name": "Alpha", "tags": ["a", "b"], "active": True},
                    {"id": 2, "name": "Beta", "tags": ["c"], "active": False},
                    {"id": 3, "name": "Gamma", "tags": [], "active": True},
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "sample_events.jsonl").write_text(
        "\n".join(json.dumps({"event": name, "seq": i, "ok": i % 2 == 0}) for i, name in enumerate(["start", "scan", "extract", "report"], start=1)) + "\n",
        encoding="utf-8",
    )
    (root / "sample_data.xml").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<catalog xmlns:dc="http://purl.org/dc/elements/1.1/">
  <title>OmniTrace Sample Catalog</title>
  <author>Alice Example</author>
  <description>Synthetic XML data for secure structure extraction.</description>
  <book id="b1" available="true">
    <dc:title>Forensic Metadata Handbook</dc:title>
    <year>2024</year>
    <link href="https://example.com/books/b1">Details</link>
  </book>
  <book id="b2" available="false">
    <dc:title>Local-First Extraction</dc:title>
    <year>2025</year>
  </book>
</catalog>
""",
        encoding="utf-8",
    )
    db_path = root / "sample_database.sqlite"
    if db_path.exists():
        db_path.unlink()
    connection = sqlite3.connect(db_path)
    try:
        connection.executescript(
            """
            CREATE TABLE people (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT,
                score REAL DEFAULT 0
            );
            CREATE TABLE notes (
                id INTEGER PRIMARY KEY,
                person_id INTEGER REFERENCES people(id),
                body TEXT
            );
            CREATE VIEW people_scores AS SELECT name, score FROM people;
            CREATE INDEX idx_people_name ON people(name);
            INSERT INTO people (name, email, score) VALUES ('Alice', 'alice@example.com', 98.5);
            INSERT INTO people (name, email, score) VALUES ('Bob', 'bob@example.com', 87.0);
            INSERT INTO notes (person_id, body) VALUES (1, 'First note'), (2, 'Second note');
            """
        )
        connection.commit()
    finally:
        connection.close()


def generate(output: Path, force: bool = False) -> list[Path]:
    output.mkdir(parents=True, exist_ok=True)
    if force:
        for path in output.iterdir():
            if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".pdf", ".docx", ".pptx", ".xlsx", ".ods", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".html", ".md", ".txt", ".wav", ".mp3", ".mp4", ".zip", ".gz", ".sqlite", ".db", ".srt"}:
                path.unlink()
    made: list[Path] = []

    def run(name: str, func) -> None:
        target = output / name
        if target.exists() and not force:
            made.append(target)
            return
        try:
            func(target)
            if target.exists():
                made.append(target)
        except Exception as exc:  # noqa: BLE001
            print(f"[skip] {name}: {type(exc).__name__}: {exc}", file=sys.stderr)

    run("sample_image.jpg", _make_image)
    run("sample_document.pdf", _make_pdf)
    run("sample_document.docx", _make_docx)
    run("sample_presentation.pptx", _make_pptx)
    run("sample_spreadsheet.xlsx", _make_xlsx)
    run("sample_workbook.ods", _make_ods)
    run("sample_audio.mp3", _make_audio)
    if not (output / "sample_audio.mp3").exists() and (output / "sample_audio.wav").exists():
        made.append(output / "sample_audio.wav")
    run("sample_video.mp4", _make_video)
    srt = output / "sample_video.srt"
    if not srt.exists() or force:
        srt.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\nWelcome to the OmniTrace sample clip.\n\n"
            "2\n00:00:01,000 --> 00:00:02,000\nExplore. Extract. Understand.\n",
            encoding="utf-8",
        )
    made.append(srt)
    _make_web_and_data(output)
    for name in ("sample_page.html", "sample_notes.md", "sample_plain.txt", "sample_data.csv", "sample_data.json", "sample_events.jsonl", "sample_data.xml", "sample_database.sqlite"):
        path = output / name
        if path.exists():
            made.append(path)
    _make_archives(output)
    for name in ("sample_archive.zip", "sample_archive.tar.gz"):
        path = output / name
        if path.exists():
            made.append(path)
    return sorted(set(made))


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate OmniTrace sample files.")
    parser.add_argument("--output", default=str(ROOT / "examples"), help="Output directory (default: examples/)")
    parser.add_argument("--force", action="store_true", help="Regenerate and overwrite existing sample files.")
    args = parser.parse_args()
    paths = generate(Path(args.output).expanduser().resolve(), force=args.force)
    print(f"Generated/verified {len(paths)} sample files in {Path(args.output).expanduser().resolve()}:")
    for path in paths:
        print(f"  {path.name:<28} {path.stat().st_size:>10} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
