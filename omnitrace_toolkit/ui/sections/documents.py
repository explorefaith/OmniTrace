"""Document Intelligence (including Spreadsheet Intelligence submenu)."""

from __future__ import annotations

from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, make_table, muted, print_header, success, warning
from omnitrace_toolkit.ui.sections.common import (
    ask_directory,
    ask_file,
    clean_path,
    require_category,
    run_analysis_interactive,
    run_custom_steps,
    section_menu,
)

DOCUMENT_CATEGORIES = {"document"}
SPREADSHEET_CATEGORIES = {"spreadsheet"}


def spreadsheet_menu(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Spreadsheet Intelligence",
        "XLSX/XLSM, XLS, ODS and CSV/TSV: sheets, hidden sheets, cells, formulas, tables and metadata.",
        breadcrumb="OmniTrace > Document Intelligence > Spreadsheet Intelligence",
    )
    muted(ctx, "Spreadsheets are parsed read-only; macros are never executed and formulas are never evaluated.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Full spreadsheet analysis", "Sheets, hidden sheets, cells, formulas, tables, timestamps and hashes"),
                ("Quick metadata", "Workbook metadata and sheet structure with minimal extra work"),
                ("Custom step pipeline", "Choose spreadsheet steps such as sheets, formulas, tables"),
                ("Export sheets to CSV / JSON", "Convert every sheet to CSV and structured JSON without evaluating formulas"),
            ],
        )
        if choice == "0":
            return
        path = ask_file(ctx, "Spreadsheet file (xlsx, xlsm, xls, ods, csv, tsv)")
        if not path:
            continue
        if not require_category(ctx, path, SPREADSHEET_CATEGORIES, "a spreadsheet"):
            continue
        if choice == "1":
            run_analysis_interactive(ctx, path, workflow="spreadsheet_full")
        elif choice == "2":
            run_analysis_interactive(ctx, path, workflow="forensic_triage", options={"ocr_enabled": False})
        elif choice == "3":
            run_custom_steps(ctx, path, categories=["spreadsheet"])
        elif choice == "4":
            from omnitrace_toolkit.extractors.spreadsheets.export import export_sheets

            output = ask_directory(ctx, "Export directory", must_exist=False, default=f"{path.stem}_sheets")
            if output is None:
                continue
            result = run_analysis_interactive(ctx, path, workflow="spreadsheet_full", show_summary=False, offer_actions=False)
            if result is None:
                continue
            try:
                exported = export_sheets(result, output, ("csv", "json"))
            except Exception as exc:  # noqa: BLE001
                error(ctx, f"Sheet export failed: {type(exc).__name__}: {exc}")
                continue
            rows = [[p.name, str(p.stat().st_size)] for p in exported]
            ctx.console.print(make_table(ctx, "Exported Sheet Files", ["File", "Bytes"], rows))
            success(ctx, f"Exported {len(exported)} file(s) to {output.expanduser().resolve()}. Formulas remain text; nothing was evaluated.")


def extract_pdf_attachments_flow(ctx: AppContext) -> None:
    path = ask_file(ctx, "PDF file")
    if not path:
        return
    if not require_category(ctx, path, DOCUMENT_CATEGORIES, "a document"):
        return
    from omnitrace_toolkit.core.file_detector import detect_file

    if detect_file(path).kind != "pdf":
        error(ctx, "Embedded attachment extraction is implemented for PDF files only.")
        return
    output = ask_directory(ctx, "Output directory for attachments (new or empty recommended)", must_exist=False, default=f"{path.stem}_attachments")
    if output is None:
        return
    try:
        from omnitrace_toolkit.extractors.documents.pdf import extract_pdf_attachments

        extracted = extract_pdf_attachments(path, output)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Attachment extraction failed: {type(exc).__name__}: {exc}")
        return
    if not extracted:
        warning(ctx, "This PDF has no embedded attachments.")
        return
    rows = [
        [item.get("name", ""), str(item.get("written")), item.get("output_path", item.get("error", "")), str(item.get("size_bytes", "")), item.get("sha256", "")]
        for item in extracted
    ]
    ctx.console.print(make_table(ctx, "Extracted PDF Attachments", ["Name", "Written", "Output / error", "Bytes", "SHA-256"], rows))
    success(ctx, "Attachments are untrusted data and were not executed. Original PDF was unchanged.")


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Document Intelligence",
        "PDF, DOCX, PPTX, TXT/Markdown, ODT/ODP, EPUB: metadata, text, structure, links, tables and attachments.",
        breadcrumb="OmniTrace > Document Intelligence",
    )
    info(ctx, "Scanned PDF pages are OCR-processed when OCR is enabled; scanned-page OCR is capped by configuration.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Full document analysis", "Metadata, text, headings, links, tables, attachments, OCR and timestamps"),
                ("Text & structure without OCR", "Skip Tesseract OCR for speed"),
                ("Quick metadata", "Embedded metadata and document properties only"),
                ("Spreadsheet Intelligence", "XLSX/XLSM, XLS, ODS, CSV and TSV workbooks"),
                ("Extract PDF embedded attachments", "Safely write attachments from a PDF to a new directory"),
                ("Custom step pipeline", "Choose document steps such as text, links, tables, attachments"),
            ],
        )
        if choice == "0":
            return
        if choice == "4":
            extract_pdf_attachments_flow(ctx)
            continue
        if choice == "5":
            path = ask_file(ctx, "Document file")
            if path and require_category(ctx, path, DOCUMENT_CATEGORIES, "a document"):
                run_custom_steps(ctx, path, categories=["document"])
            continue
        if choice == "3":
            spreadsheet_menu(ctx)
            continue
        path = ask_file(ctx, "Document file (pdf, docx, pptx, txt, md, odt, odp, epub)")
        if not path:
            continue
        if not require_category(ctx, path, DOCUMENT_CATEGORIES, "a document"):
            continue
        if choice == "1":
            run_analysis_interactive(ctx, path, workflow="document_full")
        elif choice == "2":
            run_analysis_interactive(ctx, path, workflow="document_full", options={"ocr_enabled": False})
        elif choice == "3":
            run_analysis_interactive(ctx, path, workflow="forensic_triage", options={"ocr_enabled": False})
