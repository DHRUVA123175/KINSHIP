"""App A Phase 3 entry point: Family Caregiver Copilot with real workers and verifiers."""

from __future__ import annotations

import asyncio
import sys

from kinship.apps._phase2_cli import run_app
from kinship.apps.a_family_caregiver.config import AppConfigA


def main() -> int:
    """Run the App A Phase 3 graph from the command line."""
    app = AppConfigA()
    return asyncio.run(
        run_app(
            "a_family_caregiver",
            app.workers,
            app.verifiers,
            "Please review this synthetic caregiver turn.",
        )
    )


if __name__ == "__main__":
    sys.exit(main())
