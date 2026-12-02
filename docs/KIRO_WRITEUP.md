# How we used Kiro to build KINSHIP

KINSHIP is a care coordination engine with one shared skeleton and two products: a copilot for
adult children caring for a parent (App A) and a post-discharge navigator for patients and
community health workers in Kenya (App B). It is about 12,800 non-blank lines of Python, a
Next.js 16 frontend, 13 Kiro specs, and 22 property tests. This document covers each Kiro
feature we used, what it did for the build, and where it fell short. Screenshots of the IDE,
the `.kiro/` tree, and the agents in use are in the demo video.

The `.kiro/` directory at the repository root:

```
.kiro/
  agents/     skeleton-architect.md, care-plan-reflector.md, verifier-critic.md
  hooks/      on-spec-change.hook.json, on-contracts-change.hook.json
  pbt/        triage-invariants.py, teach-back-properties.py, med-safety-properties.py,
              citation-properties.py, conftest.py, FINDINGS.md
  powers/     README.md (feature map; no third-party power installed)
  settings/   mcp.json (kinship-tools server)
  specs/      13 feature folders, each requirements.md + design.md + tasks.md
  steering/   safety-rules, citation-policy, escalation-policy, coding-standards,
              persona-family-caregiver, persona-chw
```

## 1. Kiro IDE, CLI, Web, and Crew

We built KINSHIP in **Kiro IDE**. We did not use Kiro CLI, Web, or Crew for this project, so we
cannot compare them from experience.

The work ran as one long agent conversation, split into numbered phases (bootstrap, contracts
and memory, outer graph, workers and verifiers, reflector and HITL, channels and tools, API,
frontend, testing and deploy, submission). Each phase started with a written brief and ended
with Kiro's built-in `validation` subagent checking the result against that brief. That
subagent was the most useful IDE feature we did not write ourselves. It returned FAIL in six
phases, and its findings were real. In Phase 0.5 it found that our "hooks" were not native Kiro
hooks. In Phase 2 it found a synchronous checkpointer that would have broken streaming. Some
findings stayed open across phases and were closed later, several of them by the property tests
described in section 7.

Long sessions needed summarizing. Kiro compacts the conversation when it grows too long, and
the summary carried decisions forward well (why the scheduler is a Modal cron, why there is a
single API container). Once, 24 files were reverted in the middle of a phase. The summary was
enough for Kiro to recreate them, but every suite had to be re-run to trust the result.

## 2. Custom agents

We wrote three agents in `.kiro/agents/`. Kiro IDE registers them as subagents, so the main
agent can delegate to them by name.

- **`skeleton-architect`** scaffolds a third app variant (for example, a pediatric-asthma
  navigator) from a domain description and a worker roster. Its file specifies required inputs,
  a prompt template, the exact generated layout, a JSON output report, and a hard rule: never
  edit `kinship/skeleton/`. If the new domain cannot be expressed through the six skeleton
  protocols, it stops and proposes a contract change instead of working around it. It also
  refuses to write clinical content. It creates knowledge-base files with the metadata fields
  and leaves the entries for a named reviewer.
- **`care-plan-reflector`** is the drift-detection persona. It explains reflection output,
  reviews thresholds against synthetic trajectories, and drafts reflection-brief copy. Its
  rules: start from the engine's numbers, never lower a classification, and cite every number.
- **`verifier-critic`** is an adversarial reviewer for worker outputs, prompts, fixtures, and
  knowledge-base entries. It checks for uncited claims, unresolvable citations, unsafe
  language, and lowered escalation levels, and it fails closed when it cannot check something.

How they affected the build, honestly: less than the steering docs did. Writing them early
forced us to pin down output schemas (`ReflectionDraft`, `VerifierCriticOutput`) that later
shaped the real `DriftReport` and `Verdict` types. We never ran `skeleton-architect` end to end
to generate an App C, so the claim that a third app needs no skeleton changes rests on how App
A and App B were built (section 9), not on a generated third app.

The reflector and critic files were designed to be dual-use: the same text as a Kiro subagent
at dev time and as the runtime system prompt, kept in sync by a hash test. We documented that
design before building it, and it never got built. The reflector is fully deterministic and
never reads its agent file. The verifiers' LLM pass is bound to a stub model and uses a one-line
prompt. While preparing this submission we found that the README and both agent files still
described the sync test as if it existed. We corrected all three. This is the clearest example
of spec drift in the project (section 4).

## 3. Agent hooks

There are two native Kiro hooks in `.kiro/hooks/`, both `PostFileSave` command hooks:

- **`on-spec-change`** runs `scripts/validate_specs.py` whenever a file under `.kiro/specs/` is
  saved. It checks that every feature folder has a non-empty `requirements.md`, `design.md`,
  and `tasks.md`.
- **`on-contracts-change`** runs strict Pyright on `kinship/skeleton/contracts.py` whenever that
  file is saved. The contracts module defines the six protocols both apps depend on, so a type
  error there breaks everything downstream.

Effect on the dev loop: the contracts hook caught type errors at the moment of the edit,
before a long test run. The spec hook is shallow (file presence only) and mostly confirmed that
new spec folders were complete. It would be more useful if it also checked that every task line
points to a file that exists.

KINSHIP also has eight YAML manifests in `kinship/config/hooks/`: weekly reflection, day 7, 14,
and 30 check-ins, inbound SMS, inbound WhatsApp, pre-appointment brief, and pre-escalation
verify. These are product configuration read by KINSHIP's own scheduler at runtime. Kiro does
not run them. We first put them in `.kiro/hooks/` and called them Kiro hooks. Kiro's validation
subagent pointed out that they are not, so we moved them. We mention them here only so the
distinction is clear.

## 4. Spec-driven development

`.kiro/specs/` holds 13 feature folders: skeleton-contract, outer-graph, memory-tiers,
verifier-policies, hitl-interrupts, reflector-drift-detection, kinship-scheduler, app-a,
app-b, api-backend, frontend-web, observability, and deployment. Each has three files:

- **requirements.md** says what must be true, in numbered rules that code comments cite (for
  example, "Spec section 3.1: baseline B = days 8 to 35").
- **design.md** says how it is built: types, modules, and the rejected alternatives with reasons.
- **tasks.md** is a checklist. 29 tasks are checked and 16 are open.

The order mattered. The skeleton contract (six protocols: Worker, Verifier, Tool, Channel,
MemoryBackend, EscalationPolicy) was written and type-checked before any app code, and both apps
were built against it. App B still forced two skeleton additions: a way to mark a pasted
discharge note so its danger-sign list is taught rather than escalated, and per-app plan
routers. Both went through a contract-spec change first.

Compared with vibe coding, what was better:

- **Contract clarity.** When a worker and a verifier disagreed, the spec said which one was
  wrong. Without it, the model tends to "fix" whichever file it is looking at.
- **Reviewable decisions.** The design files record rejected options, such as an in-process
  scheduler on a scale-to-zero container, so later sessions did not reopen them.
- **Better validation.** The validation subagent could check code against a written rule
  instead of against its own guess about intent.

What was harder:

- **Overhead for small changes.** A one-line fix that changes behaviour still means a spec edit.
- **Drift when code moves faster than the spec.** This bit us. The reflector spec says the
  baseline is days 8 to 35 before now. The code read events only since the last reflection, so
  every weekly reflection after the first had no baseline and returned INSUFFICIENT_DATA. Unit
  tests passed because they ran a single reflection. We found it in this final pass while
  building the demo seeder, which runs three weekly reflections in a row. The fix was small
  (`kinship/skeleton/nodes/reflector.py`), and a regression test now runs two reflections a
  week apart. The agent-file sync test in section 2 is the other example: a spec described it
  and the code never had it.
- **Specs can be wrong too.** The App B spec promised teach-back in the patient's language.
  Writing a reviewed Swahili lesson needs a source and a reviewer, which steering requires
  (section 5), so the educator teaches in English and flags "translation needed" for other
  locales. The spec should have said that from the start.

## 5. Steering docs

`.kiro/steering/` has six files. Three load on every request (`inclusion: always`):
`safety-rules.md`, `citation-policy.md`, and `escalation-policy.md`. Three load by file match:
`coding-standards.md` for Python files, `persona-family-caregiver.md` for App A and the
frontend, and `persona-chw.md` for App B.

The biggest difference came from **citation-policy.md**, because it was written as rules that
code can enforce, not as advice. Rule 1 ("one claim, at least one citation") became
`Claim.citations` with `min_length=1`, so an uncited claim cannot be constructed. Rule 2
("citations must resolve") became the citation builder, which resolves every citation and drops
claims that fail. Rule 4 ("no cross-subject citations") became a reference check in the event
log. The policy also names its own test (`.kiro/pbt/citation-properties.py`), and that suite
found two of the eleven bugs in section 7. Every layer (types, verifiers, aggregator, tests)
points back to a numbered rule, so a reviewer can trace why any line of output exists.

**safety-rules.md** changed what Kiro was willing to write. Rule 9 says that a clinical
threshold, dose, danger sign, or eligibility rule needs a source and a reviewer, and that the
agent must stop and ask if none is given. Kiro followed it consistently. It did not invent a
dose-range table, so dose-range warnings are off until a reviewed table exists. It did not
write Swahili health content. It marked every illustrative clinical example in the docs as
illustrative. Every knowledge-base entry that ships carries `source`, `reviewer`, and
`last_reviewed` fields. A demo would look richer if those rules were relaxed, and steering is
the reason they were not.

**coding-standards.md** loaded only on Python files and kept the code consistent across many
sessions: async everywhere, the async checkpointer only, structlog with no PHI in log values,
strict Pyright, and no TODO comments. The persona files shaped UI copy. The caregiver persona's
"lead with the action, then the reason, then the sources" is visible in the dashboard and
review dialogs.

The strategy that worked was to write steering as numbered, testable rules with good and bad
examples, and to name the code or test that enforces each one. Prose guidance ("be careful with
medical content") would not have survived dozens of sessions.

## 6. MCP

`kinship/skeleton/tools/mcp_server.py` is an MCP stdio server named `kinship-tools`. It exposes
KINSHIP's audited tool registry: `rxnorm_lookup`, `medlineplus_search`,
`who_clinical_guidelines`, `medicare_eligibility`, `twilio_send`, `ussd_session`,
`ocr_document`, and `vec_recall`. Every call goes through the same registry the workers use, so
it is recorded with an id, a status, and an idempotency key. `.kiro/settings/mcp.json`
registers the server for Kiro and auto-approves only the five read-only tools. An integration
test (`tests/integration/test_mcp_server.py`) starts the server and lists its tools.

What we can honestly claim:

- The **tool registry**, not MCP, is what gives workers a single audited gateway to RxNorm,
  MedlinePlus, WHO, Medicare rules, Twilio, Africa's Talking, OCR, and vector recall. Workers
  call it in-process. Without the registry, each worker would call providers directly and the
  citation policy's "tool call" source would have nothing to point to.
- **MCP** puts that same gateway in front of Kiro and any other MCP client, with the same
  audit trail. That is useful for writing fixtures and knowledge-base entries against real
  RxNorm responses instead of remembered ones.

What did not happen: the server was disabled in `mcp.json` for the whole build. Kiro's
permission rules block the agent from editing `.kiro/settings/`, so the agent could not enable
it, and we did not enable it by hand. Kiro therefore never called these tools over MCP while
building KINSHIP, and we cannot claim MCP enabled anything that was otherwise impossible. We
also found that the server exposes the two message-sending tools (`twilio_send`,
`ussd_session`) as well. They are not auto-approved, so Kiro would ask before each call, but
they should be filtered out of the editor-facing server.

## 7. Property-based testing

Four Hypothesis suites in `.kiro/pbt/` (22 property tests, `@settings(max_examples=200)` each)
cover the release-blocking requirements:

- **triage-invariants.py** (P1 to P6): any KB red-flag phrase, in any case, spacing, or
  channel, escalates at least to its KB level; routine symptoms never escalate; adding a signal
  never lowers the level; a model cannot lower a rule's level; an emergency always has an
  ungated safety message.
- **teach-back-properties.py** (T1 to T4): comprehension rises or the session escalates; the
  question is answerable from the explanation; the literacy level steps down and never rises;
  sessions match a small spec model.
- **med-safety-properties.py** (M1 to M6): every reviewed interacting pair is flagged in any
  order; adding a drug never removes a flag; duplicate therapy is flagged; the verifier catches
  a dropped flag.
- **citation-properties.py** (C1 to C5): every rendered claim has a resolvable citation, no
  citation crosses subjects, unresolvable claims are dropped, rendering keeps every citation
  code, and the builder never invents claims.

The suites drive production code, not reference models. That is why they found bugs. They
falsified 11 properties in production code, and every fix went into the code, not the
property. `.kiro/pbt/FINDINGS.md` lists each one with its shrunk counterexample. The ones unit
tests had missed:

- `"fit"` (a KB synonym for seizure) matched inside "benefit", so a Medicare question raised an
  EMERGENCY. Unit tests used whole phrases.
- `"fast stroke  signs"` with a double space was not routed to escalation. The classifier had
  its own phrase list that had drifted from the KB.
- A red flag typed into the web app was never screened. Only SMS and WhatsApp were.
- Two RxNorm lookups in one worker attempt shared an idempotency key, so the second medicine
  was never looked up. Unit tests used one medicine.
- `kb://a_family_caregiver/../../../../README@1` resolved and returned the repository README.
  Document resolution also accepted any version number.
- An unresolvable citation failed the whole turn instead of dropping one claim.
- The teach-back lesson never contained the facts its reply was scored on, so a correct answer
  could not pass.

PBT did not catch everything. The reflector baseline bug in section 4 is a property we should
have written ("a weekly sequence of reflections over rising data keeps finding the rise"). It
was found by an integration test instead.

## 8. Kiro powers

We installed no third-party power. A contributor who opens this repository in plain Kiro gets
the full specs, steering, agents, hooks, and property suites, with no undeclared dependency on
editor extensions. `.kiro/powers/README.md` records the adoption criteria we would apply (runs
without Docker, never connects the editor to production, pinned version) and maps each Kiro
feature to where it lives in the repo. A first-party `kinship-tools` power that bundles the MCP
server with "writing a worker" and "writing a verifier" skills is designed there but not built.

## 9. What the skeleton thesis looks like in code

Of about 12,800 non-blank lines of backend Python, about 10,800 are shared: the skeleton (6,600),
the API (3,500), and shared worker and verifier support (640). App A adds 870 lines and App B
adds 1,100, plus their YAML knowledge bases. An app is a roster, a persona, a knowledge base, a
channel mix, a router, and an escalation policy. Both apps go through the same graph, memory,
citation builder, HITL gate, scheduler, and API.

## 10. Lessons

1. Write steering as enforceable rules with named enforcement points. It was the highest-leverage
   Kiro feature in this project.
2. Bind property tests to production code. A property over a reference model can only find
   bugs in the model. Once ours drove the real classifier, workers, and citation builder, they
   found 11 bugs.
3. A spec describes intent, and only a test proves it. Both of our drift incidents were spec
   claims with no test behind them.
4. Use the validation subagent at the end of each phase, and keep its FAIL findings open until
   they are fixed.
5. Do not call something a Kiro feature unless Kiro runs it. We confused runtime manifests with
   Kiro hooks once, and reviewers notice.
