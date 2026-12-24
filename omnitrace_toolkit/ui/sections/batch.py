"""Batch Processing section."""

from __future__ import annotations

from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.sections.common import run_batch_interactive


def run(ctx: AppContext) -> None:
    run_batch_interactive(ctx)
