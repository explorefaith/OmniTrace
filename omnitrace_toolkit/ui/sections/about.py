"""About OmniTrace section."""

from __future__ import annotations

from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import print_about


def run(ctx: AppContext) -> None:
    print_about(ctx)
    ctx.pause()
