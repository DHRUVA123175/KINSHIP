# Kiro Powers and Kiro Features in KINSHIP

A Kiro Power is an installable package that bundles MCP tools and skills, defined by a
`plugin.json` manifest (the older `POWER.md` format is still supported). Kiro loads a power only
when the conversation matches its `keywords`, which keeps the context small.
Reference: https://kiro.dev/docs/powers.md and https://kiro.dev/docs/powers/create.md.

This file records which powers the project uses, which Kiro features carry the design, and why.

## Status at Phase 0

No third-party power is installed. The project ships with no undeclared dependencies on the
editor: a contributor with plain Kiro and this repository gets the full specs, steering, agents,
and property suites. When a power is added, it is listed in the table below with its version,
what it is used for, and the phase that introduced it.

| Power | Version | Used for | Introduced |
|---|---|---|---|
| (none yet) | | | |

## Planned: `kinship-tools` power (Phase 3)

The tool registry (`kinship/skeleton/tools/manifest.json`) will be published as a first-party power,
so that any Kiro session working on KINSHIP can call `rxnorm_lookup`, `vec_recall`, and the other
read-only tools against a local dev database while writing workers and fixtures. The layout:

```
.kiro/powers/kinship-tools/
  plugin.json                    # name, version, description, author, keywords
  mcp.json                       # stdio server: uv run python -m kinship.skeleton.tools.mcp_server
  skills/writing-a-worker/SKILL.md
  skills/writing-a-verifier/SKILL.md
```

Keywords: `kinship`, `worker`, `verifier`, `rxnorm`, `care plan`. Only `READ` tools are exposed
through the power; `EXTERNAL_SEND` tools (`twilio_send`) are never exposed to the editor.

## Kiro features that carry the design

| Feature | Where | Why |
|---|---|---|
| Specs | `.kiro/specs/` | The six protocols, the outer graph, memory tiers, both apps, reflector, verifiers, and HITL are written before code. Code changes that contradict a spec start with a spec change. |
| Steering | `.kiro/steering/` | Safety, citation, and escalation rules are `inclusion: always`, so every Kiro output in this repo is shaped by them. Personas load by `fileMatch` on each app's directory; coding standards load on Python files. |
| Custom agents | `.kiro/agents/` | `skeleton-architect` scaffolds new app variants without touching the skeleton. `care-plan-reflector` and `verifier-critic` are reviewing subagents. Their runtime prompt templates are written but not yet wired into the reflector or verifiers. |
| Hooks | `.kiro/hooks/*.hook.json` + `kinship/config/hooks/*.hook.yml` | Native Kiro hooks validate specs and contracts; product manifests drive cron, discharge-relative, inbound events, and graph lifecycle checks. Schema: `specs/kinship-scheduler/requirements.md`. |
| MCP | `.kiro/settings/mcp.json` + `kinship/skeleton/tools/manifest.json` | Kiro loads the workspace server definition from settings; the runtime registry validates its tool manifest separately. |
| Property-based testing | `.kiro/pbt/` | Release-blocking invariants (triage, teach-back, med safety, citations) as Hypothesis suites. |

## Criteria for adopting a power

1. It removes manual work that recurs every phase (for example, database inspection or deploy logs).
2. It runs locally without Docker and without granting the editor write access to production.
3. It does not expose patient data. Any power connecting to a database points at synthetic dev data only.
4. Its version is pinned and recorded here.
