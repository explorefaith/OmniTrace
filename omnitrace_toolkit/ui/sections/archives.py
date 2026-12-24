"""Archive Explorer section."""

from __future__ import annotations

from pathlib import Path

from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.text import Text

from omnitrace_toolkit.core.file_detector import detect_file
from omnitrace_toolkit.extractors.archives.common import safe_extract
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, kv_table, make_table, muted, print_header, success, warning
from omnitrace_toolkit.ui.sections.common import ask_directory, ask_file, clean_path, require_category, run_analysis_interactive, run_custom_steps, section_menu

ARCHIVE_CATEGORIES = {"archive"}
EXTRACTABLE_KINDS = {"zip", "tar", "rar"}


def extract_flow(ctx: AppContext, path: Path | None = None) -> None:
    path = path or ask_file(ctx, "Archive file (zip, tar, tar.gz, rar)")
    if not path or not require_category(ctx, path, ARCHIVE_CATEGORIES, "an archive"):
        return
    info_type = detect_file(path)
    if info_type.kind not in EXTRACTABLE_KINDS:
        error(ctx, f"Safe extraction is supported for ZIP, TAR and RAR archives; detected kind is {info_type.kind!r}.")
        return
    default_out = f"{path.stem}_extracted"
    output_raw = Prompt.ask("[primary]Extraction directory[/primary] (must be new or empty)", default=default_out, console=ctx.console).strip()
    if not output_raw:
        return
    output = clean_path(output_raw)
    if output.exists() and output.is_dir() and any(output.iterdir()):
        error(ctx, f"Extraction directory is not empty: {output}. Choose a new/empty directory to avoid overwriting files.")
        return
    warning(ctx, "Archive extraction writes untrusted files to disk. Path traversal, links, encryption and bomb limits are enforced; extracted content is never executed.")
    if not Confirm.ask(f"Extract {path.name} into {output}?", default=False, console=ctx.console):
        return
    try:
        result = safe_extract(path, info_type.kind, output, ctx.engine._build_options({}))
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Safe extraction failed: {type(exc).__name__}: {exc}")
        return
    success(ctx, f"Extracted {result['extracted_count']} file(s); skipped {result['skipped_count']} item(s). Output: {result['output_dir']}")
    if result["extracted"]:
        rows = [[item["path"], item["output_path"], str(item["size_bytes"])] for item in result["extracted"][:100]]
        ctx.console.print(make_table(ctx, "Extracted Files", ["Member", "Output path", "Bytes"], rows))
    if result["skipped"]:
        rows = [[item["path"], item["reason"]] for item in result["skipped"][:100]]
        ctx.console.print(make_table(ctx, "Skipped Members", ["Member", "Reason"], rows))
    muted(ctx, "Extracted files are untrusted data and were not executed.")


def member_flow(ctx: AppContext) -> None:
    path = ask_file(ctx, "Archive file")
    if not path or not require_category(ctx, path, ARCHIVE_CATEGORIES, "an archive"):
        return
    result = run_analysis_interactive(ctx, path, workflow="archive_audit", show_summary=False, offer_actions=False)
    if result is None:
        return
    entries = []
    for section_name in ("zip", "tar", "rar", "compressed_stream"):
        section = result.sections.get(section_name)
        if isinstance(section, dict):
            entries = section.get("entries") or []
            break
    if not entries:
        warning(ctx, "No archive entries are available for this format.")
        return
    preview_rows = [
        [str(i + 1), entry.get("path", ""), "dir" if entry.get("is_dir") else "file", str(entry.get("size", "")), str(entry.get("compressed_size", "")), entry.get("modified") or ""]
        for i, entry in enumerate(entries[:25])
    ]
    ctx.console.print(make_table(ctx, f"Archive Entries (first {len(preview_rows)} of {len(entries)})", ["#", "Path", "Kind", "Size", "Compressed", "Modified"], preview_rows))
    query = Prompt.ask("[primary]Entry number or path substring[/primary]", console=ctx.console).strip()
    if not query:
        return
    selected = None
    if query.isdigit() and 1 <= int(query) <= len(entries):
        selected = entries[int(query) - 1]
    else:
        matches = [entry for entry in entries if query.lower() in str(entry.get("path", "")).lower()]
        if len(matches) == 1:
            selected = matches[0]
        elif len(matches) > 1:
            matches = matches[:25]
            ctx.console.print(make_table(ctx, "Matching Entries", ["#", "Path", "Size"], [[str(i + 1), m.get("path", ""), str(m.get("size", ""))] for i, m in enumerate(matches)]))
            pick = Prompt.ask("Select entry number", choices=[str(i) for i in range(1, len(matches) + 1)] + ["0"], default="0", console=ctx.console)
            if pick != "0":
                selected = matches[int(pick) - 1]
        else:
            warning(ctx, "No matching archive entry.")
            return
    if selected is None:
        return
    rows = [(key, value) for key, value in selected.items() if key not in {"tree"}]
    ctx.console.print(kv_table(ctx, rows, title=f"Archive Member — {selected.get('path', '')}"))


def tree_flow(ctx: AppContext) -> None:
    path = ask_file(ctx, "Archive file")
    if not path or not require_category(ctx, path, ARCHIVE_CATEGORIES, "an archive"):
        return
    result = run_analysis_interactive(ctx, path, workflow="archive_audit", show_summary=False, offer_actions=False)
    if result is None:
        return
    tree_text = ""
    for section_name in ("zip", "tar", "rar", "compressed_stream"):
        section = result.sections.get(section_name)
        if isinstance(section, dict) and section.get("tree_text"):
            tree_text = str(section["tree_text"])
            break
    if not tree_text:
        warning(ctx, "This archive format does not expose a folder tree (single-stream compression has no member hierarchy).")
        return
    ctx.console.print(Panel(Text(tree_text, style=ctx.theme.style("text")), title=f"Folder Structure — {path.name}", border_style=ctx.theme.style("primary"), box=ctx.box, padding=(1, 2)))
    muted(ctx, "Tree is read-only and bounded; links, nested archives and unsafe paths are flagged in the full inspection.")


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Archive Explorer",
        "ZIP, TAR/TGZ/TBZ2/TXZ, RAR and single compressed streams: listing, trees, safety checks and safe extraction.",
        breadcrumb="OmniTrace > Archive Explorer",
    )
    info(ctx, "Inspection is read-only. Extraction requires explicit confirmation and enforces traversal, link, encryption, size, entry and compression-ratio limits.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Inspect archive", "Metadata, file listing, folder tree, nested archives and safety findings"),
                ("Safely extract archive", "Extract regular files into a new/empty directory with bomb and traversal protection"),
                ("View folder tree", "Render the archive folder structure as an indented ASCII tree"),
                ("Inspect archive member", "Show detailed metadata for a single archive member"),
                ("Custom step pipeline", "Choose archive steps such as listing, tree, timestamp, hash"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            path = ask_file(ctx, "Archive file")
            if path and require_category(ctx, path, ARCHIVE_CATEGORIES, "an archive"):
                run_analysis_interactive(ctx, path, workflow="archive_audit")
        elif choice == "2":
            extract_flow(ctx)
        elif choice == "3":
            tree_flow(ctx)
        elif choice == "4":
            member_flow(ctx)
        elif choice == "5":
            path = ask_file(ctx, "Archive file")
            if path and require_category(ctx, path, ARCHIVE_CATEGORIES, "an archive"):
                run_custom_steps(ctx, path, categories=["archive"])
