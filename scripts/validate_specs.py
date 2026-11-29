"""Validate Kiro feature-spec folders in ``.kiro/specs/``.

The native Kiro spec contract is one directory per feature with non-empty
``requirements.md``, ``design.md``, and ``tasks.md``. This script is intentionally deterministic
and has no network or model dependency, so Kiro can run it from a PostFileSave hook.
"""

from __future__ import annotations

import sys
from pathlib import Path

REQUIRED_FILES = ("requirements.md", "design.md", "tasks.md")


def validate_specs(root: Path) -> list[str]:
    """Return validation errors for every feature folder beneath ``root``."""
    errors: list[str] = []
    if not root.is_dir():
        return [f"spec root does not exist: {root}"]
    folders = sorted(path for path in root.iterdir() if path.is_dir())
    if not folders:
        return [f"no feature folders found under {root}"]
    for folder in folders:
        for filename in REQUIRED_FILES:
            artifact = folder / filename
            if not artifact.is_file():
                errors.append(f"{folder.name}: missing {filename}")
            elif not artifact.read_text(encoding="utf-8").strip():
                errors.append(f"{folder.name}: empty {filename}")
    flat_files = sorted(root.glob("*.md"))
    errors.extend(f"flat spec is not allowed: {path.name}" for path in flat_files)
    return errors


def main() -> int:
    """Validate the workspace specs and report a shell-compatible status."""
    root = Path(__file__).resolve().parents[1] / ".kiro" / "specs"
    errors = validate_specs(root)
    if errors:
        sys.stderr.write("Spec validation failed:\n")
        sys.stderr.write("\n".join(f"- {error}" for error in errors) + "\n")
        return 1
    spec_count = sum(1 for path in root.iterdir() if path.is_dir())
    sys.stdout.write(f"Validated {spec_count} Kiro specs.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
