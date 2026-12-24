from __future__ import annotations

import datetime as dt
import zipfile
from pathlib import Path

import pytest

from omnitrace_toolkit.core.engine import OmniTraceEngine
from omnitrace_toolkit.extractors.documents.pdf import extract_pdf_attachments, pdf_date_to_iso
from omnitrace_toolkit.extractors.documents.txt import _rtf_to_text


def test_pdf_full_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_document.pdf", options={"ocr_enabled": False})
    assert result.file_type.kind == "pdf"
    assert result.metadata["title"] == "OmniTrace Sample Report"
    assert result.metadata["author"] == "Alice Example"
    assert result.metadata["page_count"] == 2
    assert result.metadata["created"].startswith("2024-05-17T14:22:10")
    assert result.metadata["modified"].startswith("2024-05-18T10:00:00")
    section = result.sections["pdf"]
    assert section["page_count"] == 2
    assert "OmniTrace Sample Report" in result.text
    assert "Second page text" in result.text
    heading_texts = [h["text"] for h in section["headings"]]
    assert any("1. Overview" in h for h in heading_texts)
    assert any("Appendix: Page Two" in h for h in heading_texts)
    assert len(section["links"]) == 1
    assert section["links"][0]["url"] == "https://example.com/docs"
    assert len(section["tables"]) >= 1
    table = section["tables"][0]
    assert table["headers"] == ["Name", "Role", "Score"]
    assert ["Alice", "Analyst", "98"] in table["rows"]
    assert len(result.tables) == len(section["tables"])
    assert len(section["attachments"]) == 1
    attachment = section["attachments"][0]
    assert attachment["name"] == "sample_attachment.txt"
    assert attachment["size_bytes"] > 0
    assert len(attachment["sha256"]) == 64
    assert len(section["outline"]) >= 3
    assert result.field_provenance["title"] == "embedded"


def test_pdf_attachment_extraction_safe(engine, examples_dir, tmp_path):
    out = tmp_path / "attachments"
    extracted = extract_pdf_attachments(examples_dir / "sample_document.pdf", out)
    assert len(extracted) == 1
    assert extracted[0]["written"] is True
    target = Path(extracted[0]["output_path"])
    assert target.parent == out.resolve()
    assert target.read_text(encoding="utf-8").startswith("OmniTrace embedded attachment")
    # A second extraction must not overwrite the first file.
    extracted2 = extract_pdf_attachments(examples_dir / "sample_document.pdf", out)
    assert extracted2[0]["output_path"] != extracted[0]["output_path"]
    assert Path(extracted2[0]["output_path"]).name == "sample_attachment_1.txt"


def test_pdf_date_conversion():
    assert pdf_date_to_iso("D:20240517142210Z") == "2024-05-17T14:22:10+00:00"
    assert pdf_date_to_iso("D:20240517142210+02'30'").endswith("+02:30")
    assert pdf_date_to_iso("D:202405") == "2024-05-01T00:00:00+00:00"
    assert pdf_date_to_iso("garbage") is None


def test_pdf_invalid_raises(engine, tmp_path):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.7\nthis is not a real pdf")
    result = engine.analyze(path, options={"ocr_enabled": False})
    assert result.file_type.kind == "pdf"
    pdf_report = next(r for r in result.extractors if r.name == "pdf")
    assert pdf_report.status == "error"
    assert result.errors
    assert result.hashes  # engine-level facts still computed


def test_docx_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_document.docx", options={"ocr_enabled": False})
    assert result.file_type.kind == "docx"
    assert result.metadata["title"] == "OmniTrace Sample Document"
    assert result.metadata["author"] == "Bob Example"
    assert result.metadata["category"] == "Sample"
    assert result.metadata["created"].startswith("2024-05-17T09:30:00")
    section = result.sections["docx"]
    headings = [h["text"] for h in section["headings"]]
    assert "Findings" in headings
    assert "Evidence Table" in headings
    assert len(section["tables"]) == 1
    assert section["tables"][0]["headers"] == ["Item", "Category", "Value"]
    assert section["tables"][0]["rows"][1] == ["Alpha", "Metadata", "42"]
    assert any(link["url"] == "https://example.com/omnitrace" for link in section["links"])
    assert any("OmniTrace Sample Header" in hf["text"] for hf in section["headers_footers"])
    assert "This DOCX file exercises" in result.text
    assert "Table Grid" not in result.text


def test_pptx_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_presentation.pptx", options={"ocr_enabled": False})
    assert result.file_type.kind == "pptx"
    assert result.metadata["title"] == "OmniTrace Sample Deck"
    assert result.metadata["author"] == "Carol Example"
    section = result.sections["pptx"]
    assert section["slide_count"] == 3
    assert [s["title"] for s in section["slides"]] == ["OmniTrace Sample Deck", "Capabilities", "Sample Table"]
    assert any("Speaker notes" in s["notes"] for s in section["slides"])
    assert len(section["tables"]) == 1
    assert section["tables"][0]["headers"] == ["Module", "Input", "Output"]
    assert section["tables"][0]["rows"][1] == ["Image", "JPEG", "EXIF/GPS"]
    assert "Mention the plugin system" in result.text
    assert "OCR text intelligence" in result.text


def test_markdown_extraction(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_notes.md", options={"ocr_enabled": False})
    assert result.file_type.kind == "markdown"
    assert result.metadata["title"] == "OmniTrace Sample Notes"
    assert result.metadata["author"] == "Alice Example"
    assert result.metadata["keywords"] == ["omnitrace", "markdown", "sample"]
    section = result.sections["txt"]
    assert section["encoding"] == "utf-8"
    assert section["line_count"] > 10
    assert any(h["text"] == "OmniTrace Sample Notes" and h["level"] == 1 for h in section["headings"])
    assert len(section["tables"]) == 1
    assert section["tables"][0]["headers"] == ["Module", "Purpose", "Status"]
    assert ["Image", "EXIF and OCR", "Ready"] in section["tables"][0]["rows"]
    urls = {link["url"] for link in section["links"]}
    assert "https://example.com/omnitrace" in urls
    assert "docs/README.md" in urls


def test_plain_text_entities_and_encoding(engine, examples_dir, tmp_path):
    result = engine.analyze(examples_dir / "sample_plain.txt", options={"ocr_enabled": False})
    assert result.file_type.kind == "txt"
    assert "alice@example.com" in result.sections["txt"]["entities"]["emails"]
    assert any("example.com/omnitrace" in u for u in result.sections["txt"]["entities"]["urls"])
    latin = tmp_path / "latin.txt"
    latin.write_bytes("café naïve".encode("cp1252"))
    result2 = engine.analyze(latin, options={"ocr_enabled": False})
    section = result2.sections["txt"]
    assert section["lossy_decoding"] is True or section["encoding"] in {"cp1252", "latin-1"}
    assert "café" in result2.text


def test_rtf_to_text_basic():
    rtf = r"{\rtf1\ansi{\fonttbl\f0 Arial;}\f0 Hello \b OmniTrace\b0!\par Second line}"
    text = _rtf_to_text(rtf)
    assert "Hello" in text and "OmniTrace!" in text
    assert "Second line" in text
    assert "Arial" not in text


def test_odt_document_extraction(engine, tmp_path):
    from odf.opendocument import OpenDocumentText
    from odf.text import H, P

    doc = OpenDocumentText()
    doc.meta.addElement(__import__("odf.dc", fromlist=["Title"]).Title(text="ODT Sample"))
    doc.meta.addElement(__import__("odf.dc", fromlist=["Creator"]).Creator(text="Test Author"))
    doc.text.addElement(H(outlinelevel=1, text="Heading One"))
    doc.text.addElement(P(text="Hello from an OpenDocument text file."))
    path = tmp_path / "sample.odt"
    doc.save(path)
    result = engine.analyze(path, options={"ocr_enabled": False})
    assert result.file_type.kind == "odt"
    assert result.metadata["title"] == "ODT Sample"
    assert result.metadata["author"] == "Test Author"
    assert "Hello from an OpenDocument text file." in result.text
    assert any(h["text"] == "Heading One" for h in result.sections["odf_document"]["headings"])


def test_epub_document_extraction(engine, tmp_path):
    path = tmp_path / "book.epub"
    container = """<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""
    opf = """<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Sample EPUB</dc:title><dc:creator>Book Author</dc:creator><dc:language>en</dc:language><dc:identifier id="id">urn:uuid:test</dc:identifier>
    <meta property="dcterms:modified">2024-05-17T14:22:10Z</meta></metadata>
    <manifest><item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/><item id="c2" href="chapter2.xhtml" media-type="application/xhtml+xml"/></manifest>
    <spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>"""
    chapter = """<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter</title></head><body><h1>Chapter One</h1><p>Hello EPUB reader.</p><a href="https://example.com">Link</a></body></html>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", opf)
        archive.writestr("OEBPS/chapter1.xhtml", chapter)
        archive.writestr("OEBPS/chapter2.xhtml", chapter.replace("One", "Two").replace("Hello", "Second"))
    result = engine.analyze(path, options={"ocr_enabled": False})
    assert result.file_type.kind == "epub"
    assert result.metadata["title"] == "Sample EPUB"
    assert result.metadata["author"] == "Book Author"
    assert "Hello EPUB reader." in result.text
    assert "Second EPUB reader." in result.text
    section = result.sections["odf_document"]
    assert section["document_count"] == 2
    assert any(h["text"] == "Chapter One" for h in section["headings"])
    assert any(link["url"] == "https://example.com" for link in result.links)


def test_pdf_scanned_page_ocr(engine, examples_dir, tmp_path):
    import pymupdf

    pdf_path = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=400)
    page.insert_image(page.rect, filename=str(examples_dir / "sample_image.jpg"))
    doc.save(pdf_path)
    doc.close()
    result = engine.analyze(pdf_path, options={"ocr_enabled": True})
    section = result.sections["pdf"]
    assert section["ocr"]["performed"] is True
    assert section["ocr"]["pages_processed"] == 1
    assert "OMNITRACE" in (section["ocr"]["text"] or "").upper()
    assert "OMNITRACE" in result.text.upper()
    assert result.ocr["text"]
