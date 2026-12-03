# Requirements: api-backend

FastAPI backend under `/v1` serving App A (family caregiver) and App B (post-discharge, CHW
web view and SMS/USSD). Implementation: `kinship/api/`. Tests: `tests/integration/test_api_*.py`,
`tests/unit/test_api_units.py`.

## 1. General

1. Every handler is `async`. Request and response bodies are frozen Pydantic v2 models with
   `extra="forbid"`.
2. `pyright` strict and `ruff check .` pass for `kinship/api/`.
3. `make api` serves on `127.0.0.1:8000`. `/health` returns 200. `/docs` and `/openapi.json` list
   every route outside `prod`; they are disabled in `prod`.

## 2. Configuration (`kinship/api/config.py`)

1. Settings come from environment variables via pydantic-settings. Secrets are `SecretStr`.
2. A secret containing a `.env.example` placeholder marker (`replace-me`, `replace-with`) is unset.
   `PUBLIC_WEBHOOK_BASE_URL` ending in `.invalid` is unset.
3. `JWT_SECRET`, when set, is at least 32 bytes.
4. In `prod`, startup fails and names (never prints) each missing value: JWT key for the configured
   algorithm, `TWILIO_AUTH_TOKEN`, `AFRICAS_TALKING_WEBHOOK_SECRET`, `PUBLIC_WEBHOOK_BASE_URL`,
   `CONTACT_HASH_KEY`, `METRICS_TOKEN`, and a model key (`ANTHROPIC_API_KEY` or
   `OPENAI_API_KEY`); issuer, CORS origins, and webhook base URL
   must be https.
5. Langfuse and Sentry keys are optional in every environment. Without them, tracing and error
   reporting are off and startup logs `observability_disabled`.
6. In `dev` and `test`, a missing secret disables its feature, which then fails closed (401, 403, 503).

## 3. Routes

### 3.1 Auth
- `POST /v1/auth/callback` with `{"token": <JWT>}`: verifies the token, records the principal,
  sets the HttpOnly `Secure` `SameSite=Lax` session cookie and a readable CSRF cookie, and returns
  the principal and CSRF token. A present `Origin` must be on the CORS allow-list.
- `GET /v1/auth/me`: the principal.
- `POST /v1/auth/logout`: revokes the token id until its expiry and clears both cookies (204).
- JWT checks: algorithm (HS256 or RS256, one configured), signature, `iss`, `aud`, `exp`, `iat`,
  `sub`, `jti` required, leeway, maximum lifetime. Unknown roles are dropped.
- Bearer header or session cookie. Unsafe cookie-authenticated requests need the double-submit CSRF
  header and an allowed Origin (or Referer).

### 3.2 Subjects
- `GET /v1/subjects` (cursor paging, `app_id` filter), `POST /v1/subjects`,
  `GET /v1/subjects/{id}`, `PATCH /v1/subjects/{id}`.
- The creator gets the `owner` grant. Only principals with a grant can see or change a subject; others
  get 404.
- `PATCH` shallow-merges `profile` through `update_derived_state` (journaled, optimistic
  concurrency, 409 on version conflict) and can add contacts.
- Contacts are stored only as HMAC-SHA256 digests keyed by `CONTACT_HASH_KEY`; a contact already
  registered to another subject is 409; responses list only `contact_channels`.

### 3.3 Turns
- `POST /v1/apps/a/subjects/{id}/turns` and `POST /v1/apps/b/subjects/{id}/turns` with
  `{"text": ...}` return 202 with `turn_id` and stream, HITL, and audit URLs.
- The subject's app must match the route (404 otherwise).
- `attachment_kind: "discharge_note"` marks the text as a pasted or uploaded discharge note: App B
  parses and teaches from it, and the red-flag screen does not treat its listed danger signs as a
  symptom report.
- `Idempotency-Key` returns the original turn with 200.
- At most one active (queued, running, paused) turn per subject; another start is 409
  `turn_in_progress`.

### 3.4 Stream
- `GET /v1/turns/{turn_id}/stream` is SSE (sse-starlette) with event types `token`, `tool_call`,
  `worker_start`, `worker_end`, `verification`, `citation`, `hitl_pause`, `hitl_resume`, `audit`,
  `done`. Every event has an increasing integer id; `Last-Event-ID` (or `?after=`) resumes after it.
- A stream ends after `done` with `status` `paused`, `completed`, or `failed`. Failures carry only a
  code and a fixed message.
- When the in-process buffer is gone the route replays from durable state (checkpoint interrupts or
  the `run_completed` event and its citations) with `replayed: true`.
- Citation events carry the same reference code that appears in the rendered text.

### 3.5 HITL
- `GET /v1/turns/{turn_id}/hitl` lists the turn's pending interrupts (`decision_id` is the
  LangGraph interrupt id).
- `POST /v1/turns/{turn_id}/hitl/{decision_id}/resolve` with `{"option", "reason"?}`: the option
  must be one the interrupt offered (422 otherwise); the first resolution atomically claims the
  decision and later ones get 409; `decided_by` is the principal; `hitl_requested` and
  `hitl_resolved` events are written; the run resumes with `Command(resume={decision_id: ...})`.
- The HITL gate treats only `approve` as approval.

### 3.6 Reflections
- `GET /v1/subjects/{id}/reflections` (newest first) and `/{ref_id}` read
  `reflection_recorded` events; `ref_id` is the event id.

### 3.7 Audit
- `GET /v1/subjects/{id}/audit`: events in `seq` order, `after_seq` paging, `event_type` filter,
  optional `verify_chain`.
- `GET /v1/turns/{turn_id}/audit`: the turn record and every event with that `correlation_id`.

### 3.8 Webhooks
- `POST /v1/webhooks/twilio/sms` and `/twilio/whatsapp`: `X-Twilio-Signature` verified with
  `RequestValidator` against `PUBLIC_WEBHOOK_BASE_URL` + path + query. Missing or invalid: 403.
- `POST /v1/webhooks/africas-talking/ussd`: shared secret in `X-Kinship-Webhook-Token` or
  `?token=`. Missing or invalid: 403.
- Unconfigured provider secret, base URL, or contact key: 503, never accepted unverified.
- Unknown sender: empty acknowledgement (TwiML or `END` text), no turn.
- Known sender: a turn on that channel; provider retries map to the same turn; a busy subject has the
  message written to the event log instead.
- USSD waits up to `USSD_REPLY_TIMEOUT_SECONDS` and replies `END <cited text>` within 182 characters,
  never dropping citation codes.

### 3.9 Admin (role `admin`)
- `POST /v1/admin/scheduler/run/{hook_name}` with optional `subject_id` fires a cron or relative
  hook through `Scheduler.fire_hook`; webhook and lifecycle hooks are 422.
- `GET /v1/admin/scheduler/jobs` lists hooks, triggers, registration, and next run time.

### 3.10 Frontend reads
- `GET /v1/subjects/{id}/turns`: the subject's turns, newest first.
- `GET /v1/subjects/{id}/audit?tail=N`: the last N events.
- `GET /v1/subjects/{id}/citations/resolve?source=&ref=`: resolves an event, tool call, or
  knowledge-base document for this subject only; unresolvable citations return `found: false`.

## 4. Errors
Every non-2xx body is `{"error": {"code", "message", "request_id"}}`. Messages are fixed strings.
Validation errors name field locations and error types only, never input values. Unhandled
exceptions become 500 `internal_error` with no exception text or stack trace.

## 5. Observability
1. One Langfuse span per HTTP request (`start_as_current_observation`), with method, route
   template, status, request id, and duration only. Without Langfuse keys the span is a DEBUG log.
2. One `http_request` structlog record per request; `request_id` is bound to contextvars and
   returned as `X-Request-ID`. No query strings, bodies, names, or phone numbers are logged.

## 6. Rate limiting
Token buckets per route group (`default`, `auth`, `subjects`, `turns`, `streams`, `hitl`,
`webhooks`, `admin`), keyed by principal for authenticated routes and by client address otherwise,
configurable with `API_RATE_LIMITS` (JSON) and `RATE_LIMIT_ENABLED`. Exhausted buckets return 429
with `Retry-After`.

## 7. Models
See `kinship/api/schemas.py`. Contact addresses never appear in any response.
