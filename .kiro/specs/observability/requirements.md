# Requirements: observability

Code: `kinship/skeleton/observability/`. Tests: `tests/integration/test_observability.py`,
`tests/unit/test_phase8_units.py`.

## 1. Langfuse tracing
1. Each turn run segment is one trace with a root `agent` observation named `turn.<app_id>`.
   `user_id` is the opaque principal id and `session_id` is the subject id, so one subject's turns
   group into one Langfuse session.
2. Every LangGraph node is a `chain` span named `node.<name>` (through `execute_node`; `hitl_gate`
   wraps itself). A HITL interrupt is recorded as a pause, not an error.
3. Every tool call is a `tool` span named `tool.<name>` (`TracedToolRegistry`), with tool-call id,
   status, duration, and whether it was an idempotent replay.
4. Every HTTP request is a span named `http.<METHOD>` with route template, status, and duration.
5. Spans carry ids, names, codes, counts, statuses, and durations only. Inputs and outputs are
   never attached.
6. Without both Langfuse keys the tracer is a no-op.

## 2. Sentry
1. `init_sentry` runs once per process when `SENTRY_DSN` is set.
2. Unhandled exceptions are captured at the API boundary (the 500 envelope) and at the turn task
   boundary (failed turns), with tags `subject_id`, `turn_id`, `user_id`, `app_id`, `request_id`
   whenever they are known.
3. Request bodies, headers, cookies, query strings, frame locals, breadcrumbs, and exception
   messages are dropped before sending.
4. `POST /v1/admin/diagnostics/sentry` (admin) raises a deliberate unhandled exception.

## 3. Prometheus metrics
`GET /metrics` with `Authorization: Bearer <METRICS_TOKEN>` (404 when no token is configured).
Metrics: `kinship_turns_started_total`, `kinship_turns_finished_total`,
`kinship_turn_duration_seconds`, `kinship_worker_runs_total`, `kinship_verifications_total`,
`kinship_hitl_pauses_total`, `kinship_claims_total`, `kinship_citation_coverage_ratio`,
`kinship_turns_running`. Labels are bounded (app, origin, channel, status, worker, verdict,
kind); ids are never labels.

## 4. Logging
structlog. JSON lines when `LOG_FORMAT=json` or `KINSHIP_ENV=prod`, console otherwise.
Standard-library records go through the same processors. `redact_phi` runs before rendering.
