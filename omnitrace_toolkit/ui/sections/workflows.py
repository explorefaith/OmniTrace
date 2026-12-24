"""Workflow Manager section."""

from __future__ import annotations

from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.core.workflow import WorkflowError, WorkflowRunner
from omnitrace_toolkit.reports.generator import SUPPORTED_FORMATS
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, kv_table, make_table, muted, print_header, print_result_summary, result_actions, run_with_progress, success, warning
from omnitrace_toolkit.ui.sections.common import ask_directory, ask_file, ask_formats, clean_path, section_menu


def list_workflows(ctx: AppContext) -> None:
    rows = []
    for workflow in ctx.workflows.list_workflows():
        rows.append(
            [
                workflow["name"],
                workflow["title"],
                ", ".join(workflow["categories"]),
                " -> ".join(workflow["steps"]),
                workflow["output_format"],
                "built-in" if workflow["builtin"] else "custom",
            ]
        )
    ctx.console.print(make_table(ctx, "Workflows", ["Name", "Title", "Categories", "Steps", "Report", "Type"], rows))
    muted(ctx, "Built-in workflows are read-only. Create custom workflows to combine steps for your own pipeline.")


def run_workflow(ctx: AppContext) -> None:
    names = ctx.workflows.names()
    selected = Prompt.ask("[primary]Workflow name[/primary]", choices=names + ["Back"], default="Back", console=ctx.console)
    if selected == "Back":
        return
    workflow = ctx.workflows.get(selected)
    path = ask_file(ctx, "Input file")
    if not path:
        return
    default_dir = str(ctx.config.get("reporting.default_output_dir", "reports_output"))
    output = ask_directory(ctx, "Report output directory", must_exist=False, default=default_dir)
    if output is None:
        return
    formats = ask_formats(ctx, default=workflow.output_format)
    if not formats:
        return
    runner = WorkflowRunner(ctx.config, ctx.engine)
    try:
        run = run_with_progress(
            ctx,
            lambda callback: runner.run(selected, path, output_dir=output, report_formats=formats, progress=callback),
            f"Workflow: {selected}",
        )
    except WorkflowError as exc:
        error(ctx, str(exc))
        return
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Workflow run failed: {type(exc).__name__}: {exc}")
        return
    rows = [[item.step, item.status, item.detail] for item in run.steps_completed]
    ctx.console.print(make_table(ctx, f"Workflow Steps — {run.name}", ["Step", "Status", "Detail"], rows))
    if run.report_paths:
        success(ctx, f"Workflow complete in {run.duration_ms:.0f} ms. Reports:")
        for report_path in run.report_paths:
            ctx.console.print(f"  [accent]{report_path}[/accent]")
    for message in run.warnings:
        warning(ctx, message)
    if run.result is not None:
        ctx.console.print()
        print_result_summary(ctx, run.result)
        result_actions(ctx, run.result)


def create_workflow(ctx: AppContext) -> None:
    info(ctx, "Example steps: exif, gps, ocr, timestamp, hash, report")
    info(ctx, "Another example: document, text, links, tables, json_report")
    name = Prompt.ask("[primary]Workflow name[/primary] (lowercase, digits, _ or -)", console=ctx.console).strip().lower()
    if not name:
        return
    title = Prompt.ask("Title", default=name.replace("_", " ").title(), console=ctx.console).strip()
    steps_raw = Prompt.ask("Steps (comma or -> separated)", default="properties, exif, gps, timestamp, hash, report", console=ctx.console).strip()
    categories_raw = Prompt.ask("Categories (comma-separated, or * for any)", default="*", console=ctx.console).strip()
    categories = [c.strip().lower() for c in categories_raw.split(",") if c.strip()] or ["*"]
    output_format = Prompt.ask("Default report format", choices=list(SUPPORTED_FORMATS), default="json", console=ctx.console)
    description = Prompt.ask("Description", default="", console=ctx.console).strip()
    try:
        workflow = ctx.workflows.create(name, steps_raw, title=title or None, description=description, categories=categories, output_format=output_format)
    except WorkflowError as exc:
        error(ctx, str(exc))
        return
    success(ctx, f"Workflow '{workflow.name}' saved: {' -> '.join(workflow.steps)}")
    muted(ctx, f"Stored in {ctx.workflows.user_path}")


def delete_workflow(ctx: AppContext) -> None:
    custom = [w["name"] for w in ctx.workflows.list_workflows() if not w["builtin"]]
    if not custom:
        info(ctx, "There are no custom workflows to delete.")
        return
    selected = Prompt.ask("[primary]Custom workflow to delete[/primary]", choices=custom + ["Back"], default="Back", console=ctx.console)
    if selected == "Back":
        return
    if Confirm.ask(f"Delete custom workflow '{selected}'?", default=False, console=ctx.console):
        try:
            if ctx.workflows.delete(selected):
                success(ctx, f"Deleted workflow '{selected}'.")
            else:
                warning(ctx, f"Workflow '{selected}' was not found.")
        except WorkflowError as exc:
            error(ctx, str(exc))


def show_workflow(ctx: AppContext) -> None:
    selected = Prompt.ask("[primary]Workflow name[/primary]", choices=ctx.workflows.names() + ["Back"], default="Back", console=ctx.console)
    if selected == "Back":
        return
    workflow = ctx.workflows.get(selected)
    rows = [
        ("Name", workflow.name),
        ("Title", workflow.title),
        ("Description", workflow.description),
        ("Steps", " -> ".join(workflow.steps)),
        ("Categories", ", ".join(workflow.categories)),
        ("Default report", workflow.output_format),
        ("Type", "built-in" if workflow.builtin else "custom"),
        ("Created", workflow.created_at or "n/a"),
    ]
    ctx.console.print(kv_table(ctx, rows, title=f"Workflow — {workflow.name}"))


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Workflow Manager",
        "Reusable pipelines that connect extractors, forensic stages and reports.",
        breadcrumb="OmniTrace > Workflow Manager",
    )
    info(ctx, "Workflows can be built-in or saved as user TOML definitions and reused from CLI, batch and interactive modes.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("List workflows", "Show built-in and custom workflows with their step pipelines"),
                ("Run a workflow", "Execute a workflow on one file and write reports"),
                ("Create custom workflow", "Compose a new reusable step pipeline"),
                ("Show workflow details", "Inspect one workflow definition"),
                ("Delete custom workflow", "Remove a user-defined workflow"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            list_workflows(ctx)
        elif choice == "2":
            run_workflow(ctx)
        elif choice == "3":
            create_workflow(ctx)
        elif choice == "4":
            show_workflow(ctx)
        elif choice == "5":
            delete_workflow(ctx)
