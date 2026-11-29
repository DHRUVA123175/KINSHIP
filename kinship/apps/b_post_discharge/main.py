"""App B Phase 3 entry point: Post-Discharge Navigator with real workers and verifiers."""

from __future__ import annotations

import asyncio
import sys

from kinship.apps._phase2_cli import run_app
from kinship.apps.b_post_discharge.config import AppConfigB


def main() -> int:
    """Run the App B Phase 3 graph from the command line."""
    app = AppConfigB()
    return asyncio.run(
        run_app(
            "b_post_discharge",
            app.workers,
            app.verifiers,
            "Please review this synthetic post-discharge turn.",
        )
    )


if __name__ == "__main__":
    sys.exit(main())
