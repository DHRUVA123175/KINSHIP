"""Load and validate KINSHIP scheduler manifests from ``kinship/config/hooks``.

The manifests are product configuration, not Kiro IDE hooks. The loader validates the schema
before Scheduler registration so an invalid wake-up cannot silently disappear.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field

from kinship.skeleton.errors import KBLoadError
from kinship.skeleton.types import Frozen


class HookTrigger(Frozen):
    type: Literal["cron", "relative", "event", "lifecycle"]
    cron: str | None = None
    anchor_event: str | None = None
    offset: str | None = None
    source: str | None = None
    event: str | None = None
    route: str | None = None
    timezone: str | None = None
    jitter_seconds: int | None = None
    misfire_grace_seconds: int | None = None
    coalesce: bool | None = None
    at_local_time: str | None = None
    anchor_time_field: str | None = None
    auth: dict[str, object] | None = None
    respond: dict[str, object] | None = None
    blocking: bool | None = None
    before: str | None = None
    when: str | None = None


class HookTarget(Frozen):
    app: str
    node: str
    route_hint: str | None = None


class HookConfig(Frozen):
    format_version: int = 1
    schema_version: int = 1
    name: str = Field(min_length=1)
    description: str
    enabled: bool = True
    trigger: HookTrigger
    target: HookTarget
    payload: dict[str, object] = Field(default_factory=dict)
    selector: dict[str, object] | None = None
    guards: list[dict[str, object]] | None = None
    exemptions: list[dict[str, object]] | None = None
    observability: dict[str, object] | None = None
    idempotency_key: str


def load_hooks(hooks_dir: Path) -> list[HookConfig]:
    """Load every YAML product hook and reject malformed or duplicate manifests."""
    hooks: list[HookConfig] = []
    for path in sorted(hooks_dir.glob("*.hook.yml")):
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            hook = HookConfig.model_validate(raw)
        except Exception as exc:
            raise KBLoadError(f"invalid hook manifest {path}: {exc}") from exc
        if hook.name != path.name.removesuffix(".hook.yml"):
            raise KBLoadError(f"hook name does not match filename: {path}")
        hooks.append(hook)
    if len({hook.name for hook in hooks}) != len(hooks):
        raise KBLoadError("duplicate hook names")
    return hooks
