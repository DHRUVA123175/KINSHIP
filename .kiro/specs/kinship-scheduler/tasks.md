# Tasks: kinship-scheduler

- [ ] Validate every `kinship/config/hooks/*.hook.yml` manifest against the KINSHIP schema.
- [ ] Load cron and relative triggers with subject-local timezone resolution.
- [ ] Load inbound provider events only after webhook signature verification.
- [ ] Enforce the declared idempotency key before graph invocation.
- [ ] Emit `hook_fired` and lifecycle audit records with redacted fields.
- [ ] Route every fired manifest through `inbound_event_router`.
- [ ] Property-test duplicate delivery, missed-fire coalescing, and subject isolation.
