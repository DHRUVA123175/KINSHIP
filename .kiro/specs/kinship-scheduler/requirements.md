# Requirements: kinship-scheduler

Status: KINSHIP-internal runtime contract, not a Kiro IDE hook definition.

The scheduler and webhook manifests below are consumed by KINSHIP's APScheduler/webhook loader.
They live under `kinship/config/hooks/`, outside `.kiro/`, because they are product configuration,
not Kiro IDE hooks. Kiro IDE hooks use JSON with `version: "v1"`, a `hooks` array, PascalCase
editor triggers, and an `action` object. The eight `kinship/config/hooks/*.hook.yml` files use the
KINSHIP runtime schema below because cron, relative discharge wake-ups, provider webhooks, and
graph lifecycle gates are product events, not editor events.
Option C's schema is preserved unchanged, including `format_version: 1` at each manifest's root.
The manifests are validated by KINSHIP tests and loaded by the product scheduler.

## KINSHIP hook manifest schema

Files in `kinship/config/hooks/*.hook.yml` declare the stimuli that start runs or fire graph-internal checks.
The scheduler (APScheduler, async) and webhook routes load and validate them at startup with a
Pydantic model; an invalid manifest prevents startup.

```yaml
schema_version: 1                       # required, integer
name: <kebab-case, equals file stem>    # required
description: <text>                     # required
enabled: true                           # required
trigger:                                # required, one of four types
  type: cron | relative | event | lifecycle
  # cron:      cron: "<5-field>", timezone: subject | <IANA>, jitter_seconds, misfire_grace_seconds
  # relative:  anchor_event: <event kind>, offset: <ISO 8601 duration>, at_local_time: "HH:MM"
  # relative:  optional anchor_time_field (payload field to offset from instead of occurred_at)
  # event:     source: <provider>, route: <HTTP path>, event: <name>, auth: {scheme, reject_status}
  # lifecycle: before: <node>, when: <expression over state>, blocking: true | false
target:                                 # required
  app: a_family_caregiver | b_post_discharge | "*"   # "*" only for lifecycle hooks
  node: <outer-graph node name>
  route_hint: plan | reflect | escalate | null
selector: {...}                         # which subjects a cron/relative/event hook resolves to
payload: {...}                          # template; {placeholders} resolved at fire time
guards: [...]                           # list of {reason, when, action?}; a true `when` cancels firing
exemptions: [...]                       # optional; state that the hook must never hold back
idempotency_key: "<template>"           # required; duplicates are dropped by the router
observability: {log_event: <name>}
```
