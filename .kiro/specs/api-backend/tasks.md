# Tasks: api-backend

- [x] Settings with prod validation and placeholder handling (`kinship/api/config.py`).
- [x] Error envelope, request context middleware, Langfuse span per request.
- [x] JWT, cookie session, CSRF, logout revocation.
- [x] Migration `0002_api` and `ApiStore`.
- [x] Subject routes with ownership and hashed contacts.
- [x] Turn manager, per-turn graphs, SSE translation, replay.
- [x] HITL listing and resolution with atomic claim and audit events.
- [x] Reflection and audit routes.
- [x] Twilio and Africa's Talking webhooks with verification and contact routing.
- [x] Admin scheduler routes.
- [x] Token-bucket rate limiting per route group.
- [x] `tests/integration/test_api_*.py` and `tests/unit/test_api_units.py`.
- [ ] Graph-level HITL interrupt for HITL-gated tools (today the turn fails).
- [ ] HITL expiry processing.
- [ ] Shared rate-limit store and sticky stream routing for multi-instance deployments.
- [x] Per-turn reset of reducer fields in the subject thread (`turn_state_reset`).
- [x] Frontend read routes: turn list, audit tail, citation resolution.
