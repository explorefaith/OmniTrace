"""Batch Processing section."""

from __future__ import annotations

from ui.context import AppContext
from ui.sections.common import run_batch_interactive


def run(ctx: AppContext) -> None:
    run_batch_interactive(ctx)
