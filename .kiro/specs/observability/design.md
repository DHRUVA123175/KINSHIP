# Design: observability

- `GraphTracer` is a protocol injected through `GraphConfig.tracer`, `TurnManager`, and the
  request middleware; there is no module-level client. `LangfuseTracer` uses Langfuse v5
  `start_as_current_observation`, which is OpenTelemetry based, so nesting follows the async
  context across the executor's `TaskGroup`. `propagate_attributes` sets user and session on
  the trace.
- Sentry is the one process-global SDK. `turn_scope` (an isolation scope) wraps each turn task
  and each request, `set_context` adds ids as they become known (after auth and access checks),
  and `capture` reports exceptions that a boundary converts into a typed outcome.
- `KinshipMetrics` owns its own `CollectorRegistry`. The turn manager records turn, worker,
  verification, HITL, and citation-coverage metrics from the same progress events that feed SSE.
- Verification without credentials: the integration tests run the real Langfuse and Sentry SDKs
  against local capture servers and decode what they send (OTLP protobuf, Sentry envelopes).
