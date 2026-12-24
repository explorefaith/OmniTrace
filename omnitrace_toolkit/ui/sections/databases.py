"""Database Explorer section."""

from __future__ import annotations

from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import info, muted, print_header
from omnitrace_toolkit.ui.sections.common import ask_file, require_category, run_analysis_interactive, run_custom_steps, section_menu

DATABASE_CATEGORIES = {"database"}


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Database Explorer",
        "SQLite schema and bounded row samples, JSON/JSON Lines structure, and secure XML inspection.",
        breadcrumb="OmniTrace > Database Explorer",
    )
    info(ctx, "SQLite files are opened from a temporary snapshot copy; originals are never written. XML DTD/ENTITY declarations are refused.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Analyse SQLite database", "Tables, views, triggers, indexes, schema, row counts and sample rows"),
                ("Analyse JSON / JSON Lines", "Structure tree, key/type analysis, tabular records and top-level metadata"),
                ("Analyse XML", "Namespaces, element/attribute census, structure, metadata fields, feeds and links"),
                ("Custom step pipeline", "Choose database steps such as schema, tables, metadata"),
            ],
        )
        if choice == "0":
            return
        path = ask_file(ctx, "Data file")
        if not path or not require_category(ctx, path, DATABASE_CATEGORIES, "a database/structured-data file"):
            continue
        if choice in {"1", "2", "3"}:
            run_analysis_interactive(ctx, path, workflow="database_full")
        elif choice == "4":
            run_custom_steps(ctx, path, categories=["database"])
