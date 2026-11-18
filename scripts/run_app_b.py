"""Launch App B (Post-Discharge Continuity Navigator).

Equivalent to ``python -m kinship.apps.b_post_discharge``.

Kept as a script so IDE run configurations and process managers can point at a file path.
The app entry point (``kinship/apps/b_post_discharge/__main__.py``) is implemented in Phase 1.
"""

import runpy

if __name__ == "__main__":
    runpy.run_module("kinship.apps.b_post_discharge", run_name="__main__", alter_sys=True)
