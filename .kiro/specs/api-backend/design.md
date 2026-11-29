# Design: api-backend

## 1. Module map

| Module | Owns |
|---|---|
| `kinship/api/config.py` | `ApiSettings`, rate-limit rules, prod validation |
| `kinship/api/errors.py` | `ApiError`, error envelope |
| `kinship/api/security.py` | JWT verification, CSRF and Origin checks, Twilio and Africa's Talking verification, contact hashing |
| `kinship/api/middleware.py` | pure-ASGI request context (request id, span, access log, security headers, 500 fallback), error handlers, `TokenBucketLimiter` |
| `kinship/api/observability.py` | Langfuse and log tracers |
| `kinship/api/models.py`, `alembic/versions/0002_api.py` | API tables |
| `kinship/api/store.py` | async access to API tables |
| `kinship/api/runtime.py` | per-turn graphs, `TurnBroker`, `TurnManager`, model selection |
| `kinship/api/deps.py` | `ApiRuntime`, providers, access checks |
| `kinship/api/main.py` | `create_app`, lifespan, production `build_runtime` |
| `kinship/api/routes/*.py` | one router per resource |

## 2. Lifespan
`create_app(settings, runtime_factory=...)` does no I/O. The lifespan opens one `AsyncExitStack`:
memory backend, API database, failure of turns a previous process left queued or running, async
checkpointer, `TurnManager`, tracer, and the scheduler (`register`, `start`). Teardown runs in
reverse: scheduler, turns (grace period, then cancel; cancelled turns are marked failed), tracer
flush, checkpointer, databases. Tests pass a factory that injects fakes.

## 3. Tables (migration `0002_api`)
`api_users`, `subject_access`, `api_turns`, `channel_contacts`, `revoked_tokens`. Mutable
operational state; clinical facts stay in `events`. Decision: ownership lives in `subject_access`
rather than `profile.owner_id`, so access grants are not part of the clinical profile, are not
journaled as derived-state changes, and can hold several principals per subject.

`api_turns.active_subject_id` is set while a turn is active and NULL once terminal. Its unique
constraint enforces one active turn per subject on SQLite and Postgres without a lock service.

## 4. Auth
Auth.js (frontend) mints an API JWT signed with the shared `JWT_SECRET` (or an RS256 key whose
public half the API holds), because Auth.js session tokens are encrypted JWEs the API cannot read.
The browser posts it to `/v1/auth/callback` and then uses the HttpOnly cookie; SSE uses the cookie
too because `EventSource` cannot set headers. Logout revokes the `jti`.

## 5. Turns
`turn_id` is the graph `run_id` (passed in the graph input). The graph thread stays the subject
(`thread_config`). Each turn builds a fresh compiled graph with fresh worker and verifier instances
from the app config, because verifiers hold per-run state; memory, tools, model, and checkpointer
are shared. The turn runs as a background task.

## 6. Streaming
`astream_events(version="v2")` is translated:

| Graph signal | SSE event |
|---|---|
| `on_custom_event` `kinship.worker_start` | `worker_start` |
| `on_custom_event` `kinship.worker_end` | `tool_call` per recorded tool call, then `worker_end` |
| `on_custom_event` `kinship.verification` | `verification` |
| `on_chain_end` of a graph node | `audit` per audit span |
| `on_chain_end` of `citation_builder` | `citation` per citation |
| web channel token sink | `token` |
| pending interrupt after the run | `hitl_pause`, then `done` `paused` |
| resolve endpoint | `hitl_resume` |
| run end | `done` `completed` or `failed` |

The executor emits the custom events with `emit_progress` (ids, codes, counts only). Events are
appended to a per-turn buffer (`TurnStream`, bounded) that subscribers read with a cursor; finished
buffers are evicted after `TURN_RETENTION_SECONDS`, after which the stream route replays from
durable state.

The buffer and the rate limiter are per process. A multi-instance deployment needs sticky routing
by `turn_id` for live streams (replay works anywhere) and a shared rate-limit store.

## 7. Webhooks
Verification happens before the body is used. Senders map to subjects through
`channel_contacts`. The channel adapter replies to the inbound address (`from` or `phone_number`
in the channel event payload). USSD answers in the same HTTP response, waiting for the turn with a
timeout and shortening text with `fit_ussd`.

## 8. Model selection
Claude when `ANTHROPIC_API_KEY` is set, else GPT-4o when `OPENAI_API_KEY` is set, else a
deterministic stub in `dev` and `test` (startup fails in `prod`). No cross-provider fallback wrapper:
the outer graph's only model call (intent classification) already degrades to `plan` on error.

## 9. Known limitations
- Within one turn the `citations` reducer appends the same citation from several nodes, so
  `run_completed` and HITL evidence can repeat a citation. The frontend deduplicates.
- A worker calling a HITL-gated tool (`twilio_send`) without approval fails the turn
  (`turn_failed`) instead of raising a graph HITL interrupt.
- HITL expiry (`expires_at`, fallback, `system:expiry`) is not processed.
