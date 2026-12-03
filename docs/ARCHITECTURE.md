KINSHIP — Master Architecture & Context Document
Status: Production-grade spec — no hackathon compromises.
Owner: Dhruvaa (principal agent architect) + AI principal architect.
Last updated: 2026-11-17 (session 3, post-architecture-drawing).

0. North Star (read this first every session)
We are building a long-horizon care coordination engine: a LangGraph multi-agent system that reasons across weeks and months of a person's care — meds, symptoms, appointments, benefits, family comms, escalation — through whatever channel they have (web, WhatsApp, SMS, USSD).

One skeleton spawns two visibly distinct products:

App A — Family Caregiver Copilot (consumer, developed world, web + WhatsApp).
App B — Post-Discharge Continuity Navigator (LMIC, community-health-worker-facing, SMS + USSD first).
Non-negotiable principles (the bar):

Production-grade. Not a demo. Multi-million-dollar product quality.
Maximum complexity on the agentic axis (delegation, reflection, verification, HITL, memory tiers, drift detection). Simplicity only on infra we don't need.
Every output must be auditable, cited, and verifiable. No hallucinated medical/legal claims. Ever.
The skeleton's shared spine must be visually obvious; the two apps swap roster + persona + knowledge base + channel mix + escalation policy. Nothing else.
Kiro feature depth is a first-class design dimension, not an afterthought.
1. The two populations we serve (deep)
App A — Family Caregiver Copilot
Who: ~53M unpaid family caregivers in the US, ~400M globally. Typically an adult daughter 45-60, holding a job, raising kids, remotely managing an aging parent with 2-4 chronic conditions.
Fragmentation she lives in: 3-7 specialists who don't talk to each other. 5-10 medications that change every visit. Symptom drift over months tracked in her head. Medicare/Medicaid/VA paperwork. Siblings needing updates. 2am acute triage moments alone.
Why existing tools fail: Medisafe = reminders only. CaringBridge = journal only. Excel = her actual care plan. ChatGPT = no memory of her mom, no tool access, no escalation.
The agentic job: Hold a persistent model of her mom across months. On med change: check interactions via RxNorm, explain, update plan, flag for sibling. On symptom report: compare to longitudinal baseline, detect drift, route. On deadline approach: surface before it lapses. Weekly: produce reflection brief. Acute: red-flag detection with clear escalation path.
App B — Post-Discharge Continuity Navigator
Who: A patient just discharged in a low/middle-income country + the community health worker (CHW) assigned to follow up. CHW manages 100-300 households with zero pre-visit briefing.
Fragmentation: Handwritten discharge notes in clinical language often not the patient's language. Patient leaves with prescriptions they don't understand, follow-ups they won't keep, danger signs they can't recognize. 20-30% adverse events in 30 days, half preventable.
Why existing tools fail: Medic Mobile / CommCare = rule-based logistics, no reasoning. MomConnect = SMS nudges, no agentic loop. Nothing gives the CHW a synthesized pre-visit briefing.
The agentic job: Parse discharge note (any language, any format, even photo). Educate patient in their language at their literacy level, using teach-back verification. Schedule SMS check-ins on day 3/7/14/30. Triage inbound SMS replies against discharge-specific danger signs. Brief the CHW before each visit with a prioritized synthesis. Carry memory between CHW visits so the system catches drift a rotating CHW can't.
2. The user's hand-drawn architecture (transcribed from IMG_1207)
The user drew a clean first-pass topology. Verbatim transposition:

text
                [Input/memory]                    <- top
                       ^
                       |
              [Orchestrator Agent]                <- upper-middle, large
                  /         \
                 v           v
        [Supervisor 1]    [Supervisor 2]          <- middle row (App A left, App B right)
                 |           |
                 v           v
              [Tools]  (shared center)
                 |           |
                 v           v
        [worker "No"]  [worker]  [worker]         <- lower-middle, small boxes
                 |         |        |
                 v         v        v
            [Validation Agent]                     <- bottom, wide
                       ^
                       | (loop back on "Fail")
                  [back to Supervisor 1]
Annotations present: "Fail" on left edge with looping arrow. "No" inside one small box (decision-path label). Page title "Kinship". A small "Input mournity/memory" box at top.

What the drawing captured correctly (the good instincts):

Outer orchestrator → two supervisors (one per app) is the right skeleton-thesis shape.
Shared Tools box in the middle = correct: tools are common across apps.
Workers per supervisor = correct delegation pattern.
Bottom Validation Agent = correct instinct for a verifier layer.
The Fail/No loop back to supervisor = correct retry-on-failure instinct.
3. Critique against the 10-point checklist (honest)
#
Capability
In drawing?
Verdict
1	Plan-and-Execute delegation	Partial — Orchestrator→Supervisors→Workers is the right shape but plan-vs-execute is collapsed.	Needs splitting.
2	Longitudinal memory with drift detection	MISSING entirely. The Reflector node is not present.	Critical gap.
3	Tool use	Yes, Tools box exists.	Good — but must be MCP-shaped.
4	Critic / verifier loop	Partial — single Validation Agent.	Must split into per-worker-type verifiers.
5	HITL interrupts	MISSING.	Must add (escalation confirm, teach-back fail).
6	Scheduled / event-driven wake-ups	MISSING.	Must add (weekly reflection, day-7 check-in, inbound SMS).
7	Multi-channel I/O	MISSING.	Must add (web/WhatsApp/SMS/USSD adapter protocol).
8	Streamed output	Not shown.	Must add (SSE/WebSocket to frontend).
9	Per-subject isolation	Implied but not explicit.	Make subject_id a graph-state field.
10	Auditable reasoning	MISSING.	Must add trace/citation/audit layer.

Three-tier memory separation: NOT in drawing. Must split event log / derived state / working memory / episodic vector memory into distinct tiers.

Async-saver landmine: Not reflected in drawing. Must design with AsyncSqliteSaver (or AsyncPostgresSaver) from day one — sync saver breaks async streaming at runtime.

4. Enhanced architecture (production-grade)
This is the target architecture. Complexity is on the agentic axis only.

4.1 Outer graph (LangGraph StateGraph)
text
                         [Inbound Event Router]
                         /        |          \
                        v         v           v
              [Turn Intake] [Scheduled Wake] [Channel Event]
                        \         |          /
                         v        v         v
                       [Subject Loader]   <- loads Subject state by subject_id
                              |
                              v
                    [Intent Classifier]
                    /        |         \
                   v         v          v
            [Planner]   [Reflector]  [Escalation Handler]
                |            |              |
                v            v              v
            [Executor]  [Drift Engine]   [HITL Interrupt]
                |            |              |
                v            v              v
        +-------+-------+----+----+--------+--------+
        |       |       |    |    |        |        |
       [W1]   [W2]   [W3] [W4] [W5]   [Verifier]   ...
        |       |       |    |    |        |
        v       v       v    v    v        v
      [Per-worker Verifier Critic Layer]
                |
                v
        [Aggregator + Citation Builder]
                |
        +-------+-------+
        |               |
        v               v
   [HITL Gate]    [Channel Adapter]
        |               |
        v               v
   [Pause for     [Streamed Output]
    human]              |
        v               v
        +-------> [Audit + Trace Emitter] ------> [Memory Writer]
                                                              |
                                                              v
                                                      [Event Log + Derived State]
                                                              |
                                                              v
                                                      [Episodic Vector Store]
4.2 Node-by-node specification
4.2.1 Inbound Event Router (entry point)
Three input types: synchronous user turn, scheduled wake-up, inbound channel event (SMS reply, new med added externally).
All funnel through one router that tags the event with event_type and routes to the right intake node.
4.2.2 Subject Loader
Loads the relevant Subject (care recipient or patient) from the memory store by subject_id.
Pulls: derived state (current care plan, baseline, open flags), recent N events from event log, relevant episodic memories from vector store.
Injects into graph state.
4.2.3 Intent Classifier
Routes to: Planner (synchronous action needed), Reflector (scheduled wake-up), Escalation Handler (high-acuity inbound event).
This is the first conditional edge — the user's drawing collapsed this into Orchestrator; splitting it makes the system behave correctly under all three input types.
4.2.4 Planner (the orchestrator, properly split from Executor)
Reads: subject state, recent events, open flags, current turn.
Outputs: a Plan — a DAG of worker calls with dependencies, parallelism markers, and expected outputs.
This is genuinely Plan-and-Execute: the plan is a first-class artifact, persisted, replayable, and reviewable by the user (HITL optional).
4.2.5 Executor (parallel worker dispatcher)
Executes the Plan.
Independent workers run in parallel via asyncio.gather.
Dependent workers wait on prior results.
Streams token-level updates from each worker through to the channel adapter.
Each worker is itself a sub-graph with its own state, tool calls, and reflection.
4.2.6 Workers (swappable roster)
App A roster:

MedSafety — drug interaction checker via RxNorm API, dosage plausibility, duplicate therapy detection.
SymptomTriage — red-flag detection, watchful-waiting classification, escalation routing.
BenefitsNav — Medicare/Medicaid/VA eligibility reasoning, deadline tracking.
FamilyComms — drafts sibling updates in the family's preferred channel/tone.
CarePlanReflector — weekly drift brief, surfaces what changed.
App B roster:

DischargeParser — OCR + structured extraction from discharge notes (any language).
HealthEducator — patient education in local language at literacy level, with teach-back.
AdherenceMonitor — scheduled SMS check-ins, missed-dose detection.
DangerSignTriage — discharge-specific danger sign detection from inbound SMS.
CHWBriefing — pre-visit synthesized briefing for the community health worker.
Each worker implements the Worker Protocol:

python
class Worker(Protocol):
    name: str
    required_tools: list[str]
    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult: ...
4.2.7 Per-worker Verifier-Critic Layer (NOT one monolithic Validation Agent)
The user's drawing had one Validation Agent. That's wrong for production. Different outputs need different verifiers:

MedSafetyVerifier — re-checks interactions against RxNorm independently, checks dosage ranges.
TriageVerifier — red-flag classification must be confirmed by a second pass with a different prompt + temperature 0.
TeachBackVerifier — checks comprehension score against threshold, retries with simpler language on fail.
BenefitsNavVerifier — checks eligibility reasoning against actual statute text (citation grounding).
CHWBriefingVerifier — checks all referenced events actually exist in the event log (anti-hallucination).
Each verifier implements:

python
class Verifier(Protocol):
    target_worker: str
    async def verify(self, result: WorkerResult, state: SubjectState) -> Verification: ...
If verification fails, the result is sent back to the worker with the defect list (max N retries, then escalate to HITL).

4.2.8 Reflector / Drift Detection Node (THE SIGNATURE CAPABILITY)
This was entirely missing from the drawing. It must be first-class.

Triggered by scheduled wake-ups (weekly for App A; day-7/14/30 for App B) OR by the Planner when it detects "enough has changed since last reflection."
Pulls: full event log since last reflection, current derived state, prior reflections.
Computes: deltas across time (symptom drift, med adherence trend, flag open-duration).
Classifies: signal vs noise (uses statistical thresholds + LLM judgment).
Routes: surface insight to user → trigger a worker action → escalate to HITL.
Writes: new reflection event to event log; updates derived state's "current drift profile."
This is the single most demoable "this is not a chatbot" capability. Without it, KINSHIP is just a multi-agent chatbot. With it, it's a longitudinal care reasoning system.

4.2.9 HITL Interrupt Gates
Two interrupt points (LangGraph interrupt()):

EscalationConfirmation — pauses before sending any red-flag escalation to a channel. Human confirms.
TeachBackFailure — pauses when teach-back fails twice. Human decides whether to re-educate, simplify, or escalate.
(Optional third) PlanApproval — pauses for user to confirm a multi-step plan before execution. Useful for high-stakes actions.
4.2.10 Aggregator + Citation Builder
Collects verified worker results.
Builds a unified response with full citation trail (every claim links back to the event/source/tool-call that produced it).
Builds the user-facing output in the right register (language, literacy level, format).
4.2.11 Channel Adapter
Protocol:
python
class Channel(Protocol):
    async def send(self, stream: AsyncIterator[Token]) -> None: ...
    async def receive(self) -> InboundEvent: ...
Implementations:
WebChannel — SSE streaming to Next.js frontend via FastAPI.
WhatsAppChannel — Twilio API webhook + send.
SMSChannel — Twilio webhook + send.
USSDChannel — Africa's Talking webhook + send (session-based).
4.2.12 Audit + Trace Emitter
Every node emits a span to Langfuse/LangSmith.
Every tool call logged with input/output/timing.
Every output carries a citation trail.
Every HITL pause logged with the decision.
This is what makes the system credible to judges and to real users.
4.2.13 Memory Writer
Appends new events to the event log (append-only, time-stamped).
Updates derived state (current care plan, baseline, open flags).
Writes episodic embeddings to the vector store for future semantic recall.
4.3 Three-tier memory model (the user's drawing had ONE memory box — this is the fix)
Tier
Purpose
Storage
Update pattern
Event log	Append-only time-stamped facts. The source of truth.	SQLite (dev) / Postgres (prod).	Append-only. Never mutate.
Derived state	Current care plan, baseline vitals, open flags. Recomputable from event log.	Same DB, separate tables.	Recomputed on writes.
Working memory	In-flight supervisor plan, current turn context.	LangGraph StateGraph state.	Per-turn.
Episodic memory	Semantic recall over past events.	chromadb (dev) / pgvector (prod).	Embedded on write.

The Reflector reads across all four tiers.

4.4 Scheduler + Event-Driven Wake-Ups (was missing from drawing)
APScheduler (or Arq for Redis-backed) for scheduled jobs.
Scheduled jobs include:
App A: weekly reflection (Sunday 6pm local), pre-appointment brief (24h before), deadline reminders.
App B: post-discharge day-3/7/14/30 check-ins, CHW pre-visit briefs.
Webhook receivers for inbound events (patient SMS reply, externally-added new med, family member update).
All scheduled/inbound events flow through the Inbound Event Router → same graph.
4.5 Tool Registry as MCP Server (Kiro MCP showcase)
The shared Tools box in the user's drawing becomes an MCP server:

rxnorm_lookup — drug interactions, dosage ranges.
medlineplus_search — patient education retrieval.
who_clinical_guidelines — WHO guideline retrieval.
medicare_eligibility — Medicare rules reasoning (App A).
twilio_send — outbound SMS/WhatsApp (App B).
ussd_session — USSD session management (App B).
ocr_document — discharge note OCR (App B).
vec_recall — episodic memory semantic search.
All exposed via MCP; workers discover and call tools through the registry.

5. Production stack (re-evaluated, no Streamlit)
5.1 Frontend
Next.js 16 + React 19 + TypeScript + Tailwind 4 + shadcn/ui
SSE / WebSocket streaming for live agent updates.
PWA-capable (critical for caregivers on phones).
Component architecture, not Streamlit toy.
Real auth via Auth.js (NextAuth v5).
5.2 Backend
FastAPI 0.162 + Pydantic 2 + async-everywhere.
Structured logging via structlog.
OpenTelemetry traces to Langfuse.
Dependency injection for testability.
Versioned API (/v1/).
JWT validation on protected routes.
5.3 Agent layer
LangGraph 1.2.22 + LangChain 1.5.0.
AsyncSqliteSaver for dev (REQUIRED — sync saver breaks async streaming at runtime, this was reproduced by the feasibility agent).
AsyncPostgresSaver for prod (Supabase or Neon).
chromadb 1.5.9 for dev episodic memory; pgvector for prod.
Custom ToolRegistry implementing MCP server interface.
5.4 Database
Dev: SQLite (single file, zero-config).
Prod: Postgres (Supabase or Neon — managed, free tier sufficient for hackathon demo).
Alembic migrations from day one.
Schema: subjects, events, care_plans, flags, users, audit_log, reflections, teach_back_results.
5.5 LLM gateway
Primary: Claude Sonnet 4.5 (Anthropic API or AWS Bedrock).
Fallback: GPT-4o or Gemini 2.0.
Cost tracking per request.
Token budget enforcement per turn (reject if > N tokens).
Temperature 0 for verifiers; higher for reflector creativity.
5.6 Observability
Langfuse (self-hostable, OSS) for trace visualization — or LangSmith if budget allows.
Sentry for error tracking.
Every node emits a span; every tool call logged.
5.7 Deployment
Frontend: Vercel (Next.js native).
Backend: Modal (primary, sub-3s warm cold-start, ASGI-native) or Fly.io Machines (backup).
DB: Supabase (Postgres + pgvector + auth in one) for prod.
5.8 CI/CD
GitHub Actions: lint (ruff), typecheck (pyright/mypy), test (pytest + hypothesis + pytest-asyncio), E2E (Playwright).
Pre-commit hooks.
Branch protection on main.
5.9 Testing
Unit tests per worker, per verifier.
Property-based tests (PBT) with hypothesis:
Triage invariants (red-flag always escalates, never silently dismissed).
Teach-back properties (comprehension score monotonically increases with iterations OR escalates).
Med-safety properties (no two interacting drugs ever co-prescribed without flag).
Citation properties (every output claim has at least one source citation).
Integration tests for full graph execution per app.
E2E tests with Playwright for both apps.
6. Kiro .kiro/ directory (production-grade)
text
.kiro/
├── specs/
│   ├── skeleton-contract/            # requirements.md, design.md, tasks.md
│   ├── app-a-family-caregiver/       # requirements.md, design.md, tasks.md
│   ├── app-b-post-discharge/         # requirements.md, design.md, tasks.md
│   ├── reflector-drift-detection/    # requirements.md, design.md, tasks.md
│   ├── kinship-scheduler/            # requirements.md, design.md, tasks.md
│   └── verifier-policies/            # requirements.md, design.md, tasks.md
├── hooks/
│   ├── on-spec-change.hook.json       # Native Kiro PostFileSave spec validator
│   └── on-contracts-change.hook.json  # Native Kiro PostFileSave Pyright check
├── steering/
│   ├── persona-family-caregiver.md   # Empathetic daughter-facing tone
│   ├── persona-chw.md                # Clinical-but-warm CHW tone
│   ├── safety-rules.md               # UPL-safe, no medical advice, refuse-to-hallucinate
│   ├── citation-policy.md            # No claim without a citation
│   └── escalation-policy.md          # When to escalate, to whom, with what urgency
├── agents/
│   ├── skeleton-architect.md         # Custom agent: generates new app variant from skeleton
│   ├── care-plan-reflector.md        # Custom agent: drift detection persona
│   └── verifier-critic.md            # Custom agent: cross-worker verifier persona
├── settings/
│   └── mcp.json                       # Kiro workspace MCP server configuration
├── pbt/
│   ├── triage-invariants.py          # PBT: red-flag detection invariants
│   ├── teach-back-properties.py      # PBT: comprehension verification properties
│   ├── med-safety-properties.py       # PBT: drug interaction invariants
│   └── citation-properties.py        # PBT: every output claim has a citation
└── powers/
    └── README.md                      # Which Kiro powers we used and why
7. Repository structure (target)
text
kinship/
├── .kiro/                           # Above tree, committed and PUBLIC
├── skeleton/                        # The shared spine
│   ├── contracts.py                 # The 6 Protocol interfaces
│   ├── graph.py                     # build_graph() — the outer StateGraph
│   ├── nodes/
│   │   ├── intake.py
│   │   ├── planner.py
│   │   ├── executor.py
│   │   ├── verifier_critic.py
│   │   ├── reflector.py
│   │   ├── aggregator.py
│   │   ├── hitl.py
│   │   └── audit.py
│   ├── memory/
│   │   ├── event_log.py
│   │   ├── derived_state.py
│   │   ├── working_memory.py
│   │   └── episodic.py
│   ├── channels/
│   │   ├── base.py                  # Channel Protocol
│   │   ├── web.py
│   │   ├── whatsapp.py
│   │   ├── sms.py
│   │   └── ussd.py
│   ├── tools/
│   │   ├── registry.py              # ToolRegistry MCP server
│   │   ├── rxnorm.py
│   │   ├── medlineplus.py
│   │   ├── who.py
│   │   ├── twilio.py
│   │   └── ocr.py
│   └── policies/
│       ├── escalation.py
│       └── verification.py
├── apps/
│   ├── a_family_caregiver/
│   │   ├── workers/                 # MedSafety, SymptomTriage, BenefitsNav, FamilyComms, CarePlanReflector
│   │   ├── verifiers/
│   │   ├── persona/
│   │   ├── knowledge/
│   │   └── main.py                  # App A entry point
│   └── b_post_discharge/
│       ├── workers/                # DischargeParser, HealthEducator, AdherenceMonitor, DangerSignTriage, CHWBriefing
│       ├── verifiers/
│       ├── persona/
│       ├── knowledge/
│       └── main.py                 # App B entry point
├── frontend/                       # Next.js 16 app
│   ├── app/
│   ├── components/
│   └── lib/
├── api/                            # FastAPI backend
│   ├── routes/
│   ├── deps.py
│   └── main.py
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── pbt/                        # hypothesis tests
│   └── e2e/                        # Playwright
├── alembic/                        # DB migrations
├── deploy/
│   ├── modal_app.py
│   └── fly.toml
├── pyproject.toml                  # uv-managed
├── .env.example
├── Makefile                        # make app-a, make app-b, make mcp, make pbt
└── README.md
8. Open questions for the next session
These are the decisions we need to make when the user is back:

Frontend scope — full Next.js production app, or a slightly thinned "production-style" Next.js with focused pages? (Recommendation: focused but real — login, dashboard, subject detail, live agent trace viewer, reflection archive. ~5 pages.)
Database — SQLite for both dev and prod (simpler, judge-runnable locally), or Postgres via Supabase from day one? (Recommendation: SQLite dev + Supabase prod, with Alembic migrations making the switch clean.)
LLM provider — Anthropic Claude Sonnet 4.5 primary? Or OpenAI GPT-4o? Or Bedrock for multi-provider? (Recommendation: Anthropic primary, OpenAI fallback, abstracted via LangChain provider factory.)
Auth — Auth.js (NextAuth v5) full implementation, or simple demo-user-with-multiple-subjects pattern? (Recommendation: Auth.js with GitHub OAuth — gives real multi-user capability for the demo.)
Twilio / Africa's Talking — wire real integration or stub the interface? (Recommendation: stub interface with a fake channel that prints to terminal for demo; real Twilio integration as documented stretch goal. The interface is real; the impl is stubbed.)
OCR for DischargeParser — real Tesseract end-to-end, or accept text paste for demo? (Recommendation: real Tesseract wired, but accept paste as fallback. The interface accepts both.)
Langfuse vs LangSmith — self-host Langfuse (OSS, free) or use LangSmith (paid, easier)? (Recommendation: Langfuse self-hosted in a Docker container... wait, no Docker. Use Langfuse Cloud free tier, or fall back to file-based trace logging.)
Deployment target for live demo URL — Modal or Fly.io? (Recommendation: Modal primary, Fly.io backup. Both ASGI-native, both have free tiers.)
Bonus prizes to chase — Best Startup? Best Student? Ghost of Kiroween Past? Social Blitz? Bonus Blog? (Recommendation: chase Bonus Blog (100 winners, easy) + Social Blitz (5 winners) + Best Demo. Skip Startup/Student unless Dhruvaa qualifies.)
Team size — solo, or up to 3? (User mentioned solo so far but rules allow up to 3.)
9. What the user said about this session (verbatim, for context)
"lovee lets go ahead ,but before that i saw some messages from u highlighitng the word demo and providing many things that arent there ,but remeeber this is not just a demo ,we will be building very complex production grade multi million dollars worth of an applciation that helps people's lives ,soo normal things like stramlit are not proper again remeber this is not just some demo its the best of the best ."
"but dwont mean we need to compromise on anything ,as i mentioned there shouldnt be medicority at all ,all the best system design principles ,frontend and backend principles have to be maintned to a level beyond imagiantion."
"i ddint undertsand the use case in depth properly but make the agentic system heavily adnaced and right everyhting of this into ur contex becase next session is gonna be big and will detremine whetehr we win this or not"

Translation into engineering constraints:

No Streamlit. No toy UI. Real Next.js 16 frontend.
No SQLite-only prod. Real Postgres.
No stub-everything. Real integrations where they matter (RxNorm, MedlinePlus, Twilio interface real).
No skipped observability. Real Langfuse tracing.
No skipped testing. Real PBT with hypothesis.
No skipped auth. Real Auth.js.
No skipped CI. Real GitHub Actions.
Maximum complexity on agentic axis: multi-tier memory, drift detection, per-worker verifiers, HITL interrupts, MCP tool registry, scheduled wake-ups, multi-channel adapters, audit trail.
10. The next session's mission
When Dhruvaa is back, the next session will:

Confirm or revise the open questions in section 8.
Lock the final architecture.
Move into either: (a) spec writing for Kiro specs, (b) repo scaffolding, (c) protocol interface design, or (d) first vertical slice implementation.
The user said "next session is gonna be big and will determine whether we win this or not." So we treat the next session as the architecture-lock session. Everything in this doc is the baseline; the next session finalizes.