"""Launch App A (Family Caregiver Copilot).

Equivalent to ``python -m kinship.apps.a_family_caregiver``.

Kept as a script so IDE run configurations and process managers can point at a file path.
The app entry point (``kinship/apps/a_family_caregiver/__main__.py``) is implemented in Phase 1.
"""

import runpy

if __name__ == "__main__":
    runpy.run_module("kinship.apps.a_family_caregiver", run_name="__main__", alter_sys=True)
