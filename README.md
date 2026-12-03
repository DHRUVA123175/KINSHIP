<div align="center">

# KINSHIP

**Care that remembers, and shows its sources.**

A long-horizon, multi-agent care coordination engine. One skeleton, two products.

[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-0f5c53.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-0f5c53.svg)
![LangGraph 1.2](https://img.shields.io/badge/LangGraph-1.2-0f5c53.svg)
![Next.js 16](https://img.shields.io/badge/Next.js-16-0f5c53.svg)
![Tests: 237 passing](https://img.shields.io/badge/tests-237%20passing-0f5c53.svg)
![Built with Kiro](https://img.shields.io/badge/built%20with-Kiro-0f5c53.svg)

[Live demo](#live-demo) · [Demo video](#demo-video) · [Run it in 5 minutes](#run-it-locally-in-about-5-minutes) · [How it works](#how-a-turn-works) · [Kiro write-up](docs/KIRO_WRITEUP.md)

<img src="docs/images/dashboard.png" alt="KINSHIP dashboard showing three family-care people and three post-discharge patients" width="900">

</div>

---

## Contents

- [The problem](#the-problem)
- [One skeleton, two products](#one-skeleton-two-products)
- [Live demo](#live-demo) and [Demo video](#demo-video)
- [A tour of the app](#a-tour-of-the-app)
- [How a turn works](#how-a-turn-works)
- [The rules that cannot be broken](#the-rules-that-cannot-be-broken)
- [Memory: four tiers that never merge](#memory-four-tiers-that-never-merge)
- [Drift detection](#drift-detection)
- [Escalation and human review](#escalation-and-human-review)
- [Tools and MCP](#tools-and-mcp)
- [Channels](#channels)
- [API](#api)
- [Frontend](#frontend)
- [Testing, including the 11 bugs property tests found](#testing)
- [Observability](#observability)
- [Run it locally](#run-it-locally-in-about-5-minutes)
- [Demo data](#demo-data)
- [Deploy](#deploy)
- [How Kiro built this](#how-kiro-built-this)
- [Repository layout](#repository-layout)
- [Known limits](#known-limits)
- [Safety](#safety) and [License](#license)

---

## The problem

Caring for someone is mostly coordination work. Which doctor changed which medicine? Is the new
pain reliever safe with the blood thinner? What does a sibling need to hear? When does the
insurance window close? The answers are spread across portals, pill bottles, and group chats.

- In the United States, 63 million adults, nearly one in four, provided ongoing care to someone
  with a complex medical condition or disability in the past year
  ([AARP and NAC, *Caregiving in the U.S. 2025*](https://press.aarp.org/2025-07-24-New-Report-Reveals-Crisis-Point-for-Americas-63-million-Family-Caregivers)).
- Leaving hospital is a risky moment. In one prospective study, 19% of patients had an adverse
  event after discharge, and about a third of those were preventable
  ([Forster et al., *Annals of Internal Medicine*, 2003](https://pubmed.ncbi.nlm.nih.gov/12558354)).

Chatbots answer one question at a time and forget. KINSHIP keeps reasoning about one person over
weeks and months, notices slow changes, and never states a fact it cannot point to.

## One skeleton, two products

KINSHIP is a submission to the Kiroween 2026 **Skeleton Crew** category: a lean foundation that
spawns two distinct applications.

| | **App A: Family Caregiver Copilot** | **App B: Post-Discharge Continuity Navigator** |
|---|---|---|
| Who it serves | An adult child managing a parent's care remotely | A patient recently discharged in Kenya, and their community health worker (CHW) |
| Channels | Web, WhatsApp | SMS, USSD, and a CHW web view |
| Specialists (workers) | MedSafety, SymptomTriage, BenefitsNav, FamilyComms, CarePlanReflector | DischargeParser, HealthEducator, AdherenceMonitor, DangerSignTriage, CHWBriefing |
| Rhythm | Weekly reflection, brief 24 hours before each appointment | Check-ins on days 3, 7, 14, and 30 after discharge; pre-visit CHW briefings |
| Escalation targets | Caregiver, then backup caregiver or sibling, then care team | Patient safety message, then CHW, then CHW supervisor, then facility |
| Knowledge base | Red flags, drug interactions, Medicare and Medicaid rules | WHO-style danger signs (general, cardiac, obstetric), check-in cadence, teach-back rubrics |
| Code | [`kinship/apps/a_family_caregiver/`](kinship/apps/a_family_caregiver) | [`kinship/apps/b_post_discharge/`](kinship/apps/b_post_discharge) |
| Spec | [`app-a-family-caregiver`](.kiro/specs/app-a-family-caregiver/requirements.md) | [`app-b-post-discharge`](.kiro/specs/app-b-post-discharge/requirements.md) |

An app supplies a roster, a persona, a knowledge base, a channel mix, a router, and an escalation
policy. Everything else is shared.

```mermaid
pie showData
    title Backend Python, non-blank lines
    "Skeleton (graph, memory, tools, channels, policies)" : 6614
    "API (FastAPI)" : 3457
    "Shared worker and verifier support" : 642
    "App A" : 869
    "App B" : 1098
```

About **85% of the backend is one skeleton** (10,700 of 12,800 lines). App A adds about 870 lines
and App B about 1,100, plus their YAML knowledge bases.

## Live demo

> **To fill in before submitting:** the deploy has not run yet.

- Web app (Vercel): `<INSERT_VERCEL_URL>`
- API (Modal): `<INSERT_MODAL_URL>` (health check at `/health`)
- Sign in with any GitHub account. A new account starts with an empty workspace where you can add
  a person and run turns. The six seeded demo people are visible to the GitHub accounts the
  deployer passed to `make seed-demo` (see [Demo data](#demo-data)).

## Demo video

`<INSERT_YOUTUBE_URL>` (under 3 minutes). Script with timings:
[`docs/DEMO_VIDEO_SCRIPT.md`](docs/DEMO_VIDEO_SCRIPT.md).

---

## A tour of the app

All people and data below are synthetic, created by `make seed-demo`.

### Sign in

GitHub OAuth through Auth.js. The web server never forwards the session cookie to the API.
Instead it signs a 5-minute API token on each call, with roles taken from server allow-lists.

<img src="docs/images/login.png" alt="Sign-in page" width="760">

### A person's page

Ruth Alvarez is synthetic: dementia, nine medicines, a daughter managing her care from another
city. The page shows a box to ask a question with suggested prompts, open items, recent turns, the
event log, medications as entered by the caregiver, and channels.

<img src="docs/images/subject-overview.png" alt="Ruth Alvarez's overview page" width="900">

### A live turn, streamed

The caregiver asks one question. The live viewer streams each step of the graph over server-sent
events: receive, recall, triage, plan, specialists, combine, cite, review, deliver, and record.
Every specialist card shows its tool calls, its output, and its verifier's verdict. The answer
carries a source tag on every sentence.

<img src="docs/images/live-turn.png" alt="Live turn viewer with pipeline, specialists, verifiers and cited answer" width="900">

### Nothing goes to a third party without approval

A draft to a sibling, clinician, or CHW pauses the graph with LangGraph `interrupt()`. The turn
waits, checkpointed, until a person approves or rejects it, and the decision is written to the
audit trail. Emergency instructions to the user are the one thing that is never held for review.

<img src="docs/images/hitl-review.png" alt="Approve before it is sent dialog" width="900">

### Weekly reflections: drift detection

Every week the reflector compares the last 7 days with the person's own baseline from days 8 to
35. Here the caregiver's log of evening confusion episodes is classified **SIGNAL** three weeks
running, with the change score, weekly slope, and every log entry it was computed from.

<img src="docs/images/reflections.png" alt="Reflections page with trend chart and three SIGNAL findings" width="900">

### The audit trail

An append-only, SHA-256 hash-chained event log. Every input, plan, tool call, verification,
decision, and delivery is in order, grouped by turn, and the chain can be verified from the page.

<img src="docs/images/audit-trail.png" alt="Audit trail grouped by turn with Verify hash chain button" width="900">

### App B: a discharge note becomes a lesson and a briefing

A health worker pastes James Otieno's discharge note (synthetic, Kisumu County Referral Hospital).
Danger signs listed on a note are taught, not treated as a symptom report.

<img src="docs/images/app-b-discharge-note.png" alt="Discharge note form on James Otieno's page" width="900">

Three specialists run in waves. The discharge parser extracts only what the note says, and the
health educator writes a plain-language lesson with a teach-back question ("In your own words: how
will you take your medicine?"). Then the CHW briefing lists the medicines, the danger signs from
the note, and the teach-back status. Each claim is cited.

<img src="docs/images/app-b-teach-back-briefing.png" alt="App B turn with discharge parser, health educator teach-back, and CHW briefing" width="900">

### Built for phones

Caregivers read on a phone between other things, and CHWs work in the field. The web app is a
responsive, installable PWA with an offline page.

<p>
  <img src="docs/images/mobile-dashboard.png" alt="Mobile dashboard" width="270">
  &nbsp;&nbsp;
  <img src="docs/images/mobile-subject.png" alt="Mobile patient page" width="270">
</p>

---

## How a turn works

Every stimulus is an **inbound event**: a user turn, a scheduled wake-up, or a channel webhook. All
three go through the same compiled LangGraph.

```mermaid
flowchart TD
    IN([Inbound event<br/>user turn · scheduled wake · webhook]) --> R[Router]
    R --> L[Subject loader<br/>derived state, recent events, episodic recall]
    L --> C{Intent classifier<br/>KB red-flag screen on every channel}
    C -- plan --> P[Planner<br/>deterministic app router]
    C -- reflect --> RF[Reflector<br/>median/MAD drift engine]
    C -- escalate --> E[Escalation handler]
    P --> X[Executor<br/>runs steps in parallel waves]
    X --> W1[Worker] --> V1[Verifier]
    X --> W2[Worker] --> V2[Verifier]
    X --> W3[Worker] --> V3[Verifier]
    V1 & V2 & V3 -- defects --> X
    V1 & V2 & V3 --> A[Aggregator]
    RF --> E
    A --> E
    E --> PV[Pre-escalation verifier]
    PV --> H{HITL gate<br/>LangGraph interrupt}
    H -- approved or not needed --> CB[Citation builder<br/>resolve or drop every claim]
    CB --> CH[Channel adapter<br/>web SSE · WhatsApp · SMS · USSD]
    CH --> M[(Audit emitter and memory writer<br/>hash-chained event log)]
```

1. **Load.** The subject loader reads derived state, the most recent events, and the top episodic
   memories for this person only.
2. **Classify.** A deterministic screen checks the text against the knowledge base's red-flag
   table on every channel, with case, whitespace, and word-boundary normalization. A match is
   escalated immediately with a cited signal at the knowledge base's level. Scheduled wakes go to
   the reflector. Everything else is planned.
3. **Plan.** Each app ships a deterministic router: "a discharge note runs parse, then teach,
   then brief". The plan is persisted as an event.
4. **Execute.** Steps with no unmet dependencies run in parallel waves, and each step receives its
   upstream outputs.
5. **Verify.** Each worker has its own verifier. Defects send the step back for a retry with the
   defect list. Repeated defects, or running out of retries, go to a human.
6. **Escalate.** The level is the highest of the rule level, the worker level, and the verifier
   level. A model can raise a level and can never lower one.
7. **Review.** Third-party messages and escalations pause for a human. The checkpoint survives
   process restarts.
8. **Cite and deliver.** Every claim's citations are resolved. A claim that fails is dropped and
   logged, and the rest are rendered for the channel.
9. **Record.** Everything that happened is appended to the hash-chained event log.

## The rules that cannot be broken

These come from `.kiro/steering/` and are enforced in code, not only in prompts.

| Rule | Where it is enforced |
|---|---|
| **Every claim cites a source**: an event, a tool call, or a versioned KB document. Model knowledge is not a source. | `Claim.citations` has `min_length=1` (a claim cannot be constructed without one); verifiers check `CLAIM_UNCITED`; the citation builder drops unresolvable claims; property suite C1 to C5 |
| **Citations must resolve**, for this subject and this app, at the exact document version | Event-log reference checks; strict `kb://app/collection/doc@version#anchor` parsing with no path traversal; version marker check |
| **No cross-subject data** in a prompt, recall, or output | Episodic memories must cite a source event of the same subject; tool calls must belong to the subject; property C2 |
| **Emergencies come first** and are never held behind review, retries, or model calls | Red-flag screen before planning; property P6 asserts an ungated safety message |
| **Escalation is monotonic**: more evidence never lowers the level, and a model never lowers a rule's level | Pure, deterministic `EscalationPolicy`; properties P4 and P5 |
| **No diagnosis, no prescribing, no legal advice** | Persona rules, verifier `UNSAFE_LANGUAGE` checks, information-only benefits output |
| **Third-party messages are drafts** until a human approves | Workers set `REQUIRES_HITL`; the executor raises the HITL gate; workers cannot call `twilio_send` directly |
| **No clinical facts without a source and a reviewer** | Every KB entry carries `source`, `reviewer`, and `last_reviewed`; no dose table or translation ships without one |
| **No PHI in logs** | structlog redaction processor; spans and metrics carry ids and codes only |

## Memory: four tiers that never merge

```mermaid
flowchart LR
    subgraph Durable
      EL[(Event log<br/>append-only, per-subject seq,<br/>SHA-256 hash chain)]
      DS[(Derived state<br/>profile, baseline, plan, open flags<br/>recomputable from the log)]
      EP[(Episodic memory<br/>Chroma in dev, pgvector in prod<br/>MiniLM embeddings)]
    end
    WM[Working memory<br/>graph state, checkpointed<br/>AsyncSqliteSaver / AsyncPostgresSaver]
    EL -- journaled mutations --> DS
    EL -- source_event_id --> EP
    WM -- reads --> EL & DS & EP
```

- The **event log** is the source of truth. Each subject's events have a gapless sequence number
  and a hash chain (`prev_hash`, `hash`), so tampering is detectable.
- **Derived state** changes only through a `StateMutation` with optimistic concurrency, journaled
  as a `derived_state_mutated` event in the same transaction. It can always be rebuilt from the
  log.
- **Episodic memory** is vector recall. A hit is never a source by itself; it is cited through its
  `source_event_id`.
- **Working memory** is the LangGraph state, checkpointed with the async savers only. The sync
  saver breaks streaming and is banned by the coding standards.

## Drift detection

The reflector is deterministic and statistical. Per metric:

| Window | Days before now |
|---|---|
| Baseline B | 8 to 35 |
| Current C | 0 to 7 |

- `z = (median(C) - median(B)) / (1.4826 * MAD(B))`, which is a robust z-score that ignores
  single outliers.
- **SIGNAL** if `|z| >= 2.5` or the event rate rose by more than 1.5×; **WATCH** if `|z| >= 2.0`;
  **NOISE** otherwise; **INSUFFICIENT_DATA** with fewer than 7 baseline or 3 current readings.
- Every finding cites every reading it was computed from. SIGNAL findings become escalation
  signals, which the escalation policy maps to a level.

In the seeded demo, Ruth's logged evening confusion rises from about 1 a day to 9 a day over three
weeks. The three weekly reflections score it 4.05, 3.37, and 2.92, each a SIGNAL.

## Escalation and human review

| Level | Meaning | User sees | Third parties |
|---|---|---|---|
| `EMERGENCY` | Possible threat to life now | Emergency instruction with the local number, immediately | Notified after HITL confirmation |
| `URGENT` | Needs a clinician the same day | Same-day action and who to call | Drafted, HITL-confirmed |
| `ROUTINE` | Within days | Action and suggested timing | Optional draft, HITL-confirmed |
| `MONITOR` | Worth tracking | Included in the next brief | none |

Triggers include KB red flags, drift SIGNALs, benefit deadlines (App A), two failed teach-backs
on one topic (App B), and silence after check-ins for a high-risk discharge (App B). Every
decision passes the pre-escalation verifier, names a concrete next action and a reachable target,
and cites its trigger. A repeat of an open flag updates it instead of opening a new one, and never
suppresses the user-facing message.

## Tools and MCP

All external calls go through one audited **tool registry**. Every call is recorded as a
`ToolCallRecord` with an id, status, duration, and an idempotency key that includes a digest of the
arguments. That record is what a "tool call" citation points to.

| Tool | Provider | Side effect |
|---|---|---|
| `rxnorm_lookup` | NLM RxNav REST | read |
| `medlineplus_search` | MedlinePlus | read |
| `who_clinical_guidelines` | WHO publications | read |
| `medicare_eligibility` | Reviewed Medicare rules in the KB | read |
| `vec_recall` | Episodic memory (subject-scoped) | read |
| `ocr_document` | Tesseract, run in a worker thread | read |
| `twilio_send` | Twilio SMS and WhatsApp | external send |
| `ussd_session` | Africa's Talking USSD | external send |

The same registry is exposed as an **MCP stdio server**, `kinship-tools`
(`make mcp`, `kinship/skeleton/tools/mcp_server.py`), registered for Kiro in
`.kiro/settings/mcp.json`. Only the five read-only lookup tools are auto-approved.

## Channels

| Channel | Direction | Notes |
|---|---|---|
| Web | Streamed | Server-sent events with resumable `Last-Event-ID`; inline citation tags link to the audit view |
| WhatsApp | Twilio webhook in, Twilio out | Signature-verified; numbered references and a link to the full brief |
| SMS | Twilio webhook in, Twilio out | Signature-verified; short reference codes like `[K7F2]` that resolve in the web view |
| USSD | Africa's Talking | Shared-secret verified; menu sessions for feature phones |

A renderer may shorten a citation. It may never remove one (property C4).

## API

FastAPI 0.162, versioned under `/v1`, with a JWT bearer token signed by the web server (HS256 or
RS256), per-route token-bucket rate limits, request ids, CSRF checks on state-changing browser
calls, and idempotency keys on turn creation.

| Area | Endpoints |
|---|---|
| Auth | `POST /v1/auth/callback`, `GET /v1/auth/me`, `POST /v1/auth/logout` |
| Subjects | `GET /v1/subjects`, `POST /v1/subjects`, `GET` and `PATCH /v1/subjects/{id}` |
| Turns | `POST /v1/apps/a/subjects/{id}/turns`, `POST /v1/apps/b/subjects/{id}/turns`, `GET /v1/subjects/{id}/turns` |
| Streaming | `GET /v1/turns/{turn_id}/stream` (SSE) |
| Human review | `GET /v1/turns/{turn_id}/hitl`, `POST /v1/turns/{turn_id}/hitl/{decision_id}/resolve` (first resolution wins; others get 409) |
| Reflections | `GET /v1/subjects/{id}/reflections`, `GET /v1/subjects/{id}/reflections/{ref_id}` |
| Audit and citations | `GET /v1/subjects/{id}/audit`, `GET /v1/turns/{turn_id}/audit`, `GET /v1/subjects/{id}/citations/resolve` |
| Webhooks | `POST /v1/webhooks/twilio/sms`, `/twilio/whatsapp`, `/africas-talking/ussd` |
| Admin | `POST /v1/admin/scheduler/run/{hook}`, `GET /v1/admin/scheduler/jobs`, `POST /v1/admin/diagnostics/sentry` |
| Ops | `GET /health`, `GET /metrics` (Bearer `METRICS_TOKEN`, 404 otherwise) |

## Frontend

Next.js 16 (App Router), React 19, Tailwind CSS 4, shadcn/ui components, TanStack Query, and
Auth.js v5.

- The **live turn viewer** subscribes to SSE through a same-origin proxy and resumes after a
  dropped connection.
- The **review dialog** opens as soon as a turn pauses. It shows what would be sent and its
  sources, and the choice is recorded.
- **Citation sheets** resolve a reference code to the exact event, tool call, or KB document.
- **Reflections** have a trend chart across weeks plus per-finding evidence.
- **The audit trail** groups events by turn and verifies the hash chain in the browser.
- The app is an installable PWA with an offline page, and supports dark mode.

## Testing

```
uv run pytest            237 passed (unit, integration, and property tests)
make test-e2e            2 Python end-to-end flows against a running stack
make test-e2e-frontend   4 Playwright flows (desktop and Pixel 7)
cd frontend && npm test  17 Vitest component and library tests
```

The four Hypothesis suites in [`.kiro/pbt/`](.kiro/pbt) run 22 properties against production code,
with `@settings(max_examples=200)` each:

| Suite | Properties |
|---|---|
| `triage-invariants.py` | P1 red flags escalate in any case, spacing, or channel; P2 routine symptoms never escalate; P3 ambiguous symptoms are never silently passed; P4 adding a signal never lowers the level; P5 a model cannot lower a rule level; P6 an emergency always has an ungated safety message |
| `teach-back-properties.py` | T1 comprehension rises or the session escalates; T2 the question is answerable from the explanation; T3 literacy steps down and never rises; T4 sessions match the spec model |
| `med-safety-properties.py` | M1 every interacting pair is flagged; M2 order does not matter; M3 adding a drug never removes a flag; M4 an out-of-range dose always warns; M5 duplicate therapy is flagged; M6 the verifier catches a dropped flag |
| `citation-properties.py` | C1 every rendered claim has a resolvable citation; C2 no cross-subject citations; C3 unresolvable claims are dropped; C4 rendering keeps every citation code; C5 the builder never invents claims |

**They found 11 production bugs that unit tests had missed**, all fixed in the code
([`.kiro/pbt/FINDINGS.md`](.kiro/pbt/FINDINGS.md)). A few:

- "fit", a knowledge-base synonym for seizure, matched inside "benefit", so a Medicare question
  raised an EMERGENCY.
- "fast stroke  signs" with a double space was not escalated, because the classifier's phrase list
  had drifted from the knowledge base.
- Red flags typed into the web app were never screened; only SMS and WhatsApp were.
- Two RxNorm lookups in one attempt shared an idempotency key, so the second medicine was never
  looked up.
- `kb://a_family_caregiver/../../../../README@1` resolved to the repository README.

## Observability

- **Langfuse** traces for every graph node and tool call, injected through a `GraphTracer` protocol.
  Spans carry ids, codes, and durations, never payloads.
- **Sentry** with a scrubber that drops request data, frame variables, breadcrumbs, and exception
  messages.
- **Prometheus** metrics at `/metrics`: turns started, running, and finished, turn duration,
  worker runs, verifier verdicts, claims, HITL pauses, and citation coverage.
- **structlog** JSON logs in production with a PHI redaction processor.

---

## Run it locally (in about 5 minutes)

Requirements: [uv](https://docs.astral.sh/uv/) 0.13 or later (it downloads Python 3.12) and
Node 22 or later. No Docker is used anywhere.

```bash
git clone https://github.com/DHRUVA123175/KINSHIP.git && cd KINSHIP
uv sync --all-groups
cp .env.example .env
cp frontend/.env.example frontend/.env.local
make migrate
make seed-demo
```

Then fill in the two env files:

- `JWT_SECRET`, `JWT_AUDIENCE`, and `JWT_ISSUER` must be identical in `.env` and
  `frontend/.env.local`. The web server signs a short-lived API token with them on every call.
  Generate the secret with `openssl rand -base64 48`.
- `AUTH_SECRET` in `frontend/.env.local` encrypts the session cookie (`openssl rand -base64 32`).
- `GITHUB_OAUTH_CLIENT_ID` and `GITHUB_OAUTH_CLIENT_SECRET` come from a GitHub OAuth app
  (github.com/settings/developers) with the callback
  `http://localhost:3000/api/auth/callback/github`.
- Model keys (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`) are optional in dev. Without them the
  intent classifier uses a deterministic stub, and everything else runs the same.

Start the two processes:

```bash
make api                                # backend on http://localhost:8000
cd frontend && npm ci && npm run dev    # web app on http://localhost:3000
```

### Demo data

`make seed-demo` creates two users and six synthetic people by running the **real graph** over
their history (`scripts/seed_demo.py`). It moves a clock to each historical moment, runs the
production reflector and workers, and answers review pauses the way a caregiver would. It never
sends an SMS. It is idempotent: running it again changes nothing.

| Person | App | Story |
|---|---|---|
| Ruth Alvarez | A | Dementia, 9 medicines. Evening confusion rises over three weeks; three weekly reflections classify it SIGNAL; each escalation was approved by the caregiver. Neurology visit booked. |
| Harold Chen | A | Warfarin, then ibuprofen from urgent care. MedSafety flags the reviewed interaction. A family update waits for approval. |
| Dolores Brennan | A | A Medicare Part D question and a caregiver-noted enrollment deadline. |
| Grace Wanjiru | B | Discharged today: parsed plan, teach-back lesson, CHW briefing. |
| James Otieno | B | Day 7: check-ins, a passed teach-back, a reported missed dose, a pre-visit briefing. |
| Peter Kamau | B | Day 30: a month of dose reports with several misses, two CHW briefings. |

To see them in your own account, pass your numeric GitHub id (from
`https://api.github.com/users/<login>`):

```bash
uv run python scripts/seed_demo.py --caregiver-github-id <id> --chw-github-id <id>
uv run python scripts/seed_demo.py --share-with-github-id <id>   # extra accounts, repeatable
```

Add the CHW account's id to `KINSHIP_CHW_GITHUB_IDS` in `frontend/.env.local` so it gets the
health-worker role.

### Development commands

| Command | What it does |
|---|---|
| `make lint` · `make format` · `make typecheck` | ruff check, ruff format, pyright strict |
| `make test-unit` · `make test-integration` · `make test-pbt` | test tiers |
| `make test-e2e` · `make test-e2e-frontend` | end-to-end against a running stack |
| `make api` · `make web` · `make mcp` · `make cron` | backend, frontend, MCP tool server, one scheduler window |
| `make migrate` · `make seed-demo` · `make db-reset CONFIRM=yes` | local database |

Run `make help` for the full list.

## Deploy

```mermaid
flowchart LR
    U([Caregiver or CHW]) --> V[Vercel<br/>Next.js web app]
    V -- signed 5-min JWT --> M[Modal<br/>FastAPI, one container]
    MC[Modal cron<br/>every 15 min] --> M
    T[Twilio · Africa's Talking] -- webhooks --> M
    M --> S[(Supabase Postgres<br/>pgvector · checkpoints)]
    M -.-> LF[Langfuse] & SE[Sentry]
    F[Fly.io backup<br/>buildpacks, always on] --> S
```

`make deploy` checks every required setting first and stops with a list of anything missing. It
then runs Alembic migrations on Supabase, deploys the API to Modal (`deploy/modal_app.py`), and
deploys the web app to Vercel (`frontend/vercel.json`). `make deploy-fly` deploys the backup API to
Fly.io (`deploy/fly.toml`, buildpacks, no Dockerfile). `deploy/supabase.sql` is generated from the
Alembic migrations, and CI fails if it drifts.

### Deploying the web app to Vercel from GitHub

1. In Vercel, choose **Add New Project** and import `DHRUVA123175/KINSHIP`.
2. Set **Root Directory** to `frontend`. This is required: the repository root is the Python
   backend, and Vercel reads `frontend/vercel.json` only from the root directory you choose.
   Vercel then detects Next.js, runs `npm ci` and `npm run build` on Node 22, and deploys every
   push to `main`.
3. Add these environment variables (Production and Preview) before the first deploy:

   | Variable | Value |
   |---|---|
   | `AUTH_SECRET` | `openssl rand -base64 32` |
   | `AUTH_URL` | Your Vercel URL, for example `https://kinship.vercel.app` |
   | `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET` | A GitHub OAuth app whose callback is `<AUTH_URL>/api/auth/callback/github` |
   | `KINSHIP_API_URL` | The deployed API's public URL (Modal or Fly.io), not localhost |
   | `JWT_SECRET`, `JWT_AUDIENCE`, `JWT_ISSUER` | Exactly the values the API uses. `JWT_ISSUER` is usually the same as `AUTH_URL` |
   | `KINSHIP_ADMIN_GITHUB_IDS`, `KINSHIP_CHW_GITHUB_IDS` | Optional comma-separated numeric GitHub ids |

4. Deploy. The build needs no secrets. The app checks its variables on the first request and
   names any that are missing.

The web app on its own shows the sign-in page. Everything after sign-in calls the API, so the
backend must be deployed and reachable at `KINSHIP_API_URL` first.

CI: [`ci.yml`](.github/workflows/ci.yml) runs lint, types, all test tiers, and the frontend build on
every pull request. [`deploy.yml`](.github/workflows/deploy.yml) deploys `main`, and
[`e2e.yml`](.github/workflows/e2e.yml) runs the end-to-end suites nightly against staging.

Secrets are environment variables only: `.env` locally, the Modal secret `kinship-prod`, Vercel
project settings, and GitHub environment secrets in CI.

---

## How Kiro built this

KINSHIP was built in Kiro IDE, spec first. The [`.kiro/`](.kiro) directory is part of the product.

```
.kiro/
├── specs/       13 features × requirements.md, design.md, tasks.md
├── steering/    safety-rules, citation-policy, escalation-policy (always on)
│                coding-standards (Python), persona-family-caregiver, persona-chw (by path)
├── agents/      skeleton-architect, care-plan-reflector, verifier-critic
├── hooks/       on-spec-change, on-contracts-change (PostFileSave)
├── pbt/         4 property suites + FINDINGS.md (11 bugs)
├── settings/    mcp.json (kinship-tools)
└── powers/      feature map and adoption criteria
```

| Kiro feature | How it was used |
|---|---|
| **Specs** | 13 feature folders. The six-protocol skeleton contract was written and type-checked before any app code. Code comments cite spec sections. |
| **Steering** | Safety, citation, and escalation rules load on every request, written as numbered rules that each name their enforcement point. Personas load by path. |
| **Custom agents** | `skeleton-architect` scaffolds a third app without touching the skeleton; `care-plan-reflector` and `verifier-critic` review drift findings and worker outputs. |
| **Hooks** | Validate every spec folder on save; run strict Pyright when the skeleton contracts change. |
| **MCP** | The audited tool registry exposed as the `kinship-tools` stdio server. |
| **Property-based testing** | 22 properties bound to production code; 11 real bugs found and fixed. |

The full write-up, including what did not work, is in
[`docs/KIRO_WRITEUP.md`](docs/KIRO_WRITEUP.md). There is also a blog post
([`docs/BONUS_BLOG.md`](docs/BONUS_BLOG.md)) and a submission checklist
([`docs/SUBMISSION_CHECKLIST.md`](docs/SUBMISSION_CHECKLIST.md)).

## Repository layout

```
.kiro/                 specs, steering, IDE hooks, custom agents, MCP settings, PBT suites
kinship/
├── skeleton/          shared spine
│   ├── contracts.py   the six protocols and every cross-module model
│   ├── graph.py       the compiled outer graph
│   ├── nodes/         router, loader, classifier, planner, executor, reflector, escalation, HITL
│   ├── memory/        event log, derived state, episodic store, working memory
│   ├── tools/         registry, real tools, MCP server
│   ├── channels/      web, WhatsApp, SMS, USSD
│   ├── knowledge/     KB loader, red-flag screen, phrase matching
│   ├── policies/      escalation policy
│   ├── observability/ Langfuse, Sentry, Prometheus, logging
│   └── scheduler.py   cron, discharge-relative, and inbound hooks
├── apps/
│   ├── a_family_caregiver/   workers, verifiers, routing, knowledge
│   └── b_post_discharge/     workers, verifiers, routing, teach-back, knowledge
├── api/               FastAPI app, routes, runtime, store, security
└── config/hooks/      runtime scheduler manifests (8 hooks)
frontend/              Next.js 16 web app, Playwright and Vitest tests
tests/                 unit/, integration/, pbt/, e2e/
alembic/               async migrations
deploy/                Modal, Fly.io, Vercel, Supabase
scripts/               demo seeding, launchers, spec validation, SQL rendering
docs/                  architecture, Kiro write-up, demo script, blog, checklist, images
```

## Known limits

These are stated plainly because judges and users should know them.

- The verifiers' independent LLM pass is wired to a stub model that always answers "pass". The
  deterministic citation, safety, and domain checks run on every result.
- The health educator teaches in English only. Other locales get "translation needed" until a
  reviewed translation exists.
- The App A review dialog can show the worker's summary sentence instead of the full draft text.
- No reviewed dose-range table ships, so dose-range warnings are off.
- A caregiver-supplied benefits deadline is stored in the event log but does not yet become a
  dated open item.
- The API runs as one container, because stream buffers and rate limits live in process memory.

## Safety

KINSHIP does not diagnose, prescribe, or give legal advice, and it does not replace emergency
services. All demo and test data is synthetic. See
[`.kiro/steering/safety-rules.md`](.kiro/steering/safety-rules.md).

## License

Apache License 2.0. See [LICENSE](LICENSE).
