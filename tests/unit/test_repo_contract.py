"""Repository contract tests: the .kiro/ directory and scaffold stay well-formed.

These guard Phase 0 invariants that later phases rely on: hook manifests match the schema in
.kiro/specs/kinship-scheduler/requirements.md,
the MCP manifest lists every tool the app specs require,
steering files carry valid Kiro front matter, and .kiro/ is never gitignored.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
KIRO = ROOT / ".kiro"

HOOK_REQUIRED = {"schema_version", "name", "description", "enabled", "trigger", "target"}
TRIGGER_TYPES = {"cron", "relative", "event", "lifecycle"}
APPS = {"a_family_caregiver", "b_post_discharge", "*"}
EXPECTED_TOOLS = {
    "rxnorm_lookup",
    "medlineplus_search",
    "who_clinical_guidelines",
    "medicare_eligibility",
    "twilio_send",
    "ussd_session",
    "ocr_document",
    "vec_recall",
}
PROTOCOLS = ("Worker", "Verifier", "Channel", "ToolRegistry", "MemoryBackend", "EscalationPolicy")

HOOK_FILES = sorted((ROOT / "kinship" / "config" / "hooks").glob("*.hook.yml"))
IDE_HOOK_FILES = sorted((KIRO / "hooks").glob("*.hook.json"))
STEERING_FILES = sorted((KIRO / "steering").glob("*.md"))
SPEC_NAMES = {
    "skeleton-contract",
    "outer-graph",
    "memory-tiers",
    "app-a-family-caregiver",
    "app-b-post-discharge",
    "reflector-drift-detection",
    "verifier-policies",
    "hitl-interrupts",
    "kinship-scheduler",
    "api-backend",
    "frontend-web",
    "observability",
    "deployment",
}


def _load_json(path: Path) -> dict[str, Any]:
    loaded: object = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict), f"{path.name} must be a JSON mapping"
    return cast("dict[str, Any]", loaded)


def _front_matter(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path.name}: front matter must be the first line"
    block = text[4 : text.index("\n---\n", 4)]
    loaded: object = yaml.safe_load(block)
    assert isinstance(loaded, dict)
    return cast("dict[str, Any]", loaded)


def test_eight_scheduler_manifests_exist() -> None:
    assert len(HOOK_FILES) == 8


@pytest.mark.parametrize("path", HOOK_FILES, ids=lambda p: p.name)
def test_scheduler_manifest_schema(path: Path) -> None:
    loaded: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    hook = cast("dict[str, Any]", loaded)
    assert set(hook) >= {"format_version", *HOOK_REQUIRED}
    assert hook["format_version"] == 1
    assert hook["schema_version"] == 1
    assert hook["name"] == path.name.removesuffix(".hook.yml")
    trigger = cast("dict[str, Any]", hook["trigger"])
    assert trigger["type"] in TRIGGER_TYPES
    target = cast("dict[str, Any]", hook["target"])
    assert target["app"] in APPS
    assert isinstance(target["node"], str)
    assert target["node"]
    assert "idempotency_key" in hook


def test_native_ide_hooks_use_kiro_schema() -> None:
    assert {path.name for path in IDE_HOOK_FILES} == {
        "on-spec-change.hook.json",
        "on-contracts-change.hook.json",
    }
    for path in IDE_HOOK_FILES:
        hook = _load_json(path)
        assert set(hook) == {"version", "hooks"}
        assert hook["version"] == "v1"
        definitions = cast("list[dict[str, Any]]", hook["hooks"])
        assert len(definitions) == 1
        definition = definitions[0]
        assert definition["trigger"] == "PostFileSave"
        assert definition["action"]["type"] == "command"
        assert definition["action"]["command"].startswith("uv run")


def test_mcp_manifest_lists_every_registry_tool() -> None:
    manifest = cast(
        "dict[str, Any]",
        json.loads(
            (ROOT / "kinship" / "skeleton" / "tools" / "manifest.json").read_text(encoding="utf-8")
        ),
    )
    tools = cast("list[dict[str, Any]]", manifest["tools"])
    assert {t["name"] for t in tools} == EXPECTED_TOOLS
    for tool in tools:
        assert tool["sideEffect"] in {"read", "write", "external_send"}
        assert tool["inputSchema"]["type"] == "object"
    assert (
        "kinship-tools"
        in json.loads((KIRO / "settings" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    )


def test_native_spec_folders_exist() -> None:
    folders = {p.name for p in (KIRO / "specs").iterdir() if p.is_dir()}
    assert folders == SPEC_NAMES
    for name in SPEC_NAMES:
        assert {p.name for p in (KIRO / "specs" / name).iterdir()} == {
            "requirements.md",
            "design.md",
            "tasks.md",
        }
    assert not list((KIRO / "specs").glob("*.md"))


def test_scheduler_spec_documents_product_config_location() -> None:
    scheduler = (KIRO / "specs" / "kinship-scheduler" / "requirements.md").read_text()
    assert "kinship/config/hooks/*.hook.yml" in scheduler
    assert "not a Kiro IDE hook definition" in scheduler
    assert "format_version: 1" in scheduler


def test_mcp_uses_kiro_workspace_schema() -> None:
    config = _load_json(KIRO / "settings" / "mcp.json")
    assert set(config) == {"mcpServers"}
    server = config["mcpServers"]["kinship-tools"]
    assert server["command"] == "uv"
    assert server["args"][:3] == ["run", "python", "-m"]


@pytest.mark.parametrize("path", STEERING_FILES, ids=lambda p: p.name)
def test_steering_front_matter(path: Path) -> None:
    meta = _front_matter(path)
    assert meta["inclusion"] in {"always", "fileMatch", "manual", "auto"}
    if meta["inclusion"] == "fileMatch":
        assert meta["fileMatchPattern"]


def test_skeleton_contract_defines_six_protocols() -> None:
    spec = (KIRO / "specs" / "skeleton-contract" / "requirements.md").read_text(encoding="utf-8")
    for name in PROTOCOLS:
        assert f"class {name}(Protocol):" in spec


def test_kiro_directory_is_not_gitignored() -> None:
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    patterns = [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
    assert not any(".kiro" in p for p in patterns)


def test_dependencies_are_pinned_exactly() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    groups = cast("dict[str, list[str]]", project["dependency-groups"])
    deps = [*cast("list[str]", project["project"]["dependencies"])]
    for group in groups.values():
        deps.extend(group)
    for dep in deps:
        assert "==" in dep, f"{dep} is not pinned with =="
        assert not any(op in dep for op in (">=", "<=", "~=", "^", "!=")), dep
