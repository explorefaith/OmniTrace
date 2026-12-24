#!/usr/bin/env python3
"""Repository entry point for OmniTrace Toolkit.

Explore. Extract. Understand.
Creator: @explorefaith
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure local package imports work when invoked from another working directory.
_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def main() -> None:
    try:
        from omnitrace_toolkit.ui.cli import app
    except ModuleNotFoundError as exc:
        missing = exc.name or str(exc)
        print(
            "OmniTrace could not start because a required Python dependency is missing: "
            f"{missing}\n\n"
            "Install the package and dependencies with:\n"
            "  python -m pip install -e .\n\n"
            "Or install the runtime dependencies only:\n"
            "  python -m pip install -r requirements.txt\n\n"
            "If you are using the project virtual environment, run:\n"
            "  .venv/bin/python main.py",
            file=sys.stderr,
        )
        raise SystemExit(2) from exc
    app()


if __name__ == "__main__":
    main()
