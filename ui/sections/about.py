"""About OmniTrace section."""

from __future__ import annotations

from ui.context import AppContext
from ui.display import print_about


def run(ctx: AppContext) -> None:
    print_about(ctx)
    ctx.pause()
