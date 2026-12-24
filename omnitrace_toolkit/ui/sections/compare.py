"""Metadata Comparison section."""

from __future__ import annotations

import json
from pathlib import Path

from rich.panel import Panel
from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.core.utils import utc_now_iso
from omnitrace_toolkit.reports.common import report_metadata
from omnitrace_toolkit.tools.metadata_comparator import compare_results
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, kv_table, make_table, muted, print_header, run_with_progress, success
from omnitrace_toolkit.ui.sections.common import ask_file, clean_path, section_menu


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Metadata Comparison",
        "Compare two files field-by-field: metadata, GPS, timestamps, hashes, sections, text and OCR.",
        breadcrumb="OmniTrace > Metadata Comparison",
    )
    info(ctx, "Both files are analysed with the same engine and options before comparison.")
    while True:
        choice = section_menu(ctx, [("Compare two files", "Run both through the engine and show every difference")])
        if choice == "0":
            return
        left_path = ask_file(ctx, "First file")
        if not left_path:
            continue
        right_path = ask_file(ctx, "Second file")
        if not right_path:
            continue
        use_ocr = Confirm.ask("Run OCR on both files if applicable? (slower)", default=False, console=ctx.console)
        options = {"ocr_enabled": use_ocr}
        try:
            left = run_with_progress(ctx, lambda cb: ctx.engine.analyze(left_path, options=options, progress=cb), f"Analysing {left_path.name}")
            right = run_with_progress(ctx, lambda cb: ctx.engine.analyze(right_path, options=options, progress=cb), f"Analysing {right_path.name}")
        except Exception as exc:  # noqa: BLE001
            error(ctx, f"Comparison analysis failed: {type(exc).__name__}: {exc}")
            continue
        comparison = compare_results(left, right)
        ctx.console.print()
        status = "IDENTICAL metadata/text" if comparison["identical"] else f"{comparison['difference_count']} difference group(s)"
        byte_status = {True: "YES — at least one shared hash matches", False: "NO — no shared hash matches", None: "unknown (no shared hash algorithm)"}.get(comparison["byte_identical"], "unknown")
        ctx.console.print(
            Panel(
                f"Left:  {left.artifact.path}\nRight: {right.artifact.path}\n\n"
                f"Overall: [primary]{status}[/primary]\nByte-identical: [primary]{byte_status}[/primary]\n"
                f"Metadata fields: {comparison['metadata']['left_field_count']} vs {comparison['metadata']['right_field_count']} "
                f"({len(comparison['metadata']['changed_fields'])} changed, {len(comparison['metadata']['only_in_left'])} only-left, {len(comparison['metadata']['only_in_right'])} only-right)\n"
                f"Text similarity: {comparison['text']['similarity_ratio']:.2%}   OCR similarity: {comparison['ocr_text']['similarity_ratio']:.2%}",
                title="Comparison Summary",
                border_style=ctx.theme.style("primary"),
                box=ctx.box,
            )
        )
        if comparison["metadata"]["changed_fields"]:
            rows = [
                [item["field"], item["left"], item["right"], f"{item.get('left_provenance') or ''} / {item.get('right_provenance') or ''}"]
                for item in comparison["metadata"]["changed_fields"]
            ]
            ctx.console.print(make_table(ctx, "Changed Metadata Fields", ["Field", "Left", "Right", "Provenance L/R"], rows))
        if comparison["metadata"]["only_in_left"] or comparison["metadata"]["only_in_right"]:
            rows = [[field, "yes" if field in comparison["metadata"]["only_in_left"] else "", "yes" if field in comparison["metadata"]["only_in_right"] else ""] for field in sorted(set(comparison["metadata"]["only_in_left"]) | set(comparison["metadata"]["only_in_right"]))]
            ctx.console.print(make_table(ctx, "Fields Present in Only One File", ["Field", "Only left", "Only right"], rows))
        if not comparison["gps"]["equal"]:
            rows = [[field, str(vals["left"]), str(vals["right"])] for field, vals in comparison["gps"]["differences"].items()]
            ctx.console.print(make_table(ctx, "GPS Differences", ["Field", "Left", "Right"], rows))
        if not comparison["timestamps"]["equal"]:
            rows = [[key, str(vals["left"]), str(vals["right"])] for key, vals in comparison["timestamps"]["changes"].items()]
            ctx.console.print(make_table(ctx, "Timestamp Differences", ["Aspect", "Left", "Right"], rows))
        changed_sections = [name for name, info_item in comparison["sections"].items() if not info_item["identical"]]
        if changed_sections:
            rows = [[name, "yes" if comparison["sections"][name]["left_present"] else "no", "yes" if comparison["sections"][name]["right_present"] else "no"] for name in changed_sections]
            ctx.console.print(make_table(ctx, "Structured Sections That Differ", ["Section", "Left present", "Right present"], rows))
        for note in comparison.get("notes") or []:
            muted(ctx, note)
        if Confirm.ask("Save comparison JSON?", default=False, console=ctx.console):
            default_path = f"comparison_{left_path.stem}_vs_{right_path.stem}.json"
            target_raw = Prompt.ask("Output JSON path", default=default_path, console=ctx.console).strip()
            if target_raw:
                target = clean_path(target_raw)
                if target.exists() and not Confirm.ask(f"{target} exists. Overwrite?", default=False, console=ctx.console):
                    continue
                try:
                    payload = {
                        "report": {**report_metadata(), "report_title": "OmniTrace Metadata Comparison", "generated_at": utc_now_iso()},
                        "comparison": comparison,
                        "left_result": left.to_dict(),
                        "right_result": right.to_dict(),
                    }
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    success(ctx, f"Comparison written to {target.resolve()}")
                except OSError as exc:
                    error(ctx, f"Could not write comparison JSON: {exc}")
