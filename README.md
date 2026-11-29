# KINSHIP

KINSHIP is a long-horizon care coordination engine. It is a LangGraph multi-agent system that
reasons across weeks and months of one person's care (medications, symptoms, appointments,
benefits, family communication, escalation) through whatever channel that person has: web,
WhatsApp, SMS, or USSD.

One skeleton spawns two products:

| | App A: Family Caregiver Copilot | App B: Post-Discharge Continuity Navigator |
|---|---|---|
| Users | Adult children managing a parent's care remotely | Recently discharged patients and their community health workers (CHWs) in low- and middle-income countries |
| Channels | Web, WhatsApp | SMS, USSD, web (CHW) |
| Workers | MedSafety, SymptomTriage, BenefitsNav, FamilyComms, CarePlanReflector | DischargeParser, HealthEducator, AdherenceMonitor, DangerSignTriage, CHWBriefing |
| Rhythm | Weekly reflection, pre-appointment briefs | Day 7, 14, 30 check-ins, pre-visit CHW briefs |
| Spec | [`.kiro/specs/app-a-family-caregiver/requirements.md`](.kiro/specs/app-a-family-caregiver/requirements.md) | [`.kiro/specs/app-b-post-discharge/requirements.md`](.kiro/specs/app-b-post-discharge/requirements.md) |

The apps differ only in roster, persona, knowledge base, channel mix, and escalation policy.
Everything else is the shared skeleton.

## Status

Phase 0 (bootstrap) is complete: repository layout, `.kiro/` specs and steering, dependency
manifest, tooling, migrations scaffold, and CI. Application code starts in Phase 1. Commands
that need application code (`app-a`, `app-b`, `api`, `mcp`, `seed-demo`) exist in the Makefile
and fail with a clear error until their phase lands.

## Architecture

```
inbound event (user turn | scheduled wake | channel webhook)
  -> router -> subject loader -> intent classifier
       -> planner -> executor -> [worker -> verifier]* (parallel, retried on defects)
       -> reflector -> drift engine (signal vs noise)
       -> escalation handler -> pre-escalation verifier -> HITL gate
  -> aggregator + citation builder -> channel adapter (streamed)
  -> audit emitter -> memory writer
```

- **Plan and execute.** The planner writes a persisted DAG of worker steps; the executor fans
  out independent steps in parallel.
- **Per-worker verifiers.** Every worker has its own adversarial verifier (temperature 0,
  independent tool re-queries). Failures retry with a defect list, then go to a human.
- **Reflector and drift detection.** Scheduled reflections compare current windows with
  baselines using robust statistics, then an LLM explains (and may only raise) the findings.
- **Human in the loop.** LangGraph `interrupt()` gates escalation confirmations, teach-back
  failures, and exhausted verification. Emergency instructions to the user are never gated.
- **Memory tiers.** Append-only, hash-chained event log; derived state recomputable from it;
  working memory in checkpointed graph state; episodic vector recall. They never merge.
- **Citations.** Every user-facing claim cites an event, a tool call, or a versioned
  knowledge-base document. Uncited claims are dropped before rendering.
- **Async throughout.** `AsyncSqliteSaver` in dev, `AsyncPostgresSaver` in prod. The sync
  saver breaks streaming and is banned.

Specs: [skeleton contract](.kiro/specs/skeleton-contract/requirements.md),
[outer graph](.kiro/specs/outer-graph/requirements.md), [memory tiers](.kiro/specs/memory-tiers/requirements.md),
[reflector](.kiro/specs/reflector-drift-detection/requirements.md),
[verifiers](.kiro/specs/verifier-policies/requirements.md), [HITL](.kiro/specs/hitl-interrupts/requirements.md).

## Repository layout

```
.kiro/                specs, steering, runtime hook manifests, custom agents, MCP manifest, PBT suites
kinship/skeleton/     shared spine: contracts, graph nodes, memory, channels, tools, policies
kinship/apps/         a_family_caregiver/, b_post_discharge/ (workers, verifiers, persona, knowledge)
kinship/api/          FastAPI backend, versioned under /v1
frontend/             Next.js 16 app (Phase 7)
tests/                unit/, integration/, pbt/, e2e/
alembic/              async migrations
deploy/               Modal and Fly.io configuration (Phase 8)
scripts/              launchers and demo seeding
```

## Setup

Requirements: [uv](https://docs.astral.sh/uv/) 0.13 or later. uv downloads Python 3.12
automatically. Node 22 or later is needed only for the frontend.

```bash
make install          # uv sync --all-groups, plus pre-commit hooks once this is a git repo
cp .env.example .env  # then fill in API keys
make migrate          # create the dev SQLite schema (Phase 1 onward)
make app-a            # or: uv run python -m kinship.apps.a_family_caregiver
```

No Docker is used anywhere.

## Development commands

Run `make help` for the full list.

| Command | What it does |
|---|---|
| `make lint` / `make format` | ruff check and format |
| `make typecheck` | pyright in strict mode |
| `make test-unit`, `make test-integration`, `make test-e2e` | test tiers |
| `make pbt` | Hypothesis property suites (`.kiro/pbt/`, `tests/pbt/`) |
| `make test` | unit, integration, and property tests |
| `make api`, `make web`, `make mcp` | backend, frontend, MCP tool server |
| `make migrate`, `make db-reset CONFIRM=yes`, `make seed-demo` | local database |

## How this project uses Kiro

The `.kiro/` directory is part of the product and is committed:

- **Specs** define every contract before code is written.
- **Steering** applies the safety, citation, and escalation rules to every Kiro session in the
  repo, plus per-app persona rules and coding standards.
- **Custom agents**: `skeleton-architect` scaffolds a new app variant; `care-plan-reflector`
  and `verifier-critic` double as the source of the runtime system prompts.
- **Hook manifests** declare KINSHIP's scheduled and event-driven wake-ups.
- **MCP**: Kiro's workspace server definition is `.kiro/settings/mcp.json`; the runtime tool manifest is `kinship/skeleton/tools/manifest.json`.
- **Property-based tests** for the release-blocking invariants.

See [`.kiro/powers/README.md`](.kiro/powers/README.md) for the feature map. The full Kiro
write-up will live at `docs/kiro-writeup.md` and is written alongside the final phase.

## Deployment

- **API:** Modal (primary), Fly.io Machines (backup). `.github/workflows/deploy.yml` deploys to
  Modal on pushes to `main` once `deploy/modal_app.py` exists (Phase 8).
- **Frontend:** Vercel.
- **Database:** Supabase Postgres with pgvector; Alembic migrations run before each deploy.
- **Secrets:** environment variables only (see `.env.example`); in CI, repository secrets.

## Safety notice

KINSHIP does not diagnose, prescribe, or give legal advice, and it does not replace emergency
services. See [`.kiro/steering/safety-rules.md`](.kiro/steering/safety-rules.md).

## License

Apache License 2.0. See [LICENSE](LICENSE).
