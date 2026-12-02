# Building KINSHIP: A Production-Grade Multi-Agent Care Coordination Engine with Kiro

*Written as part of the Kiroween 2026 hackathon.*

Caring for someone is mostly coordination work. You track which doctor changed which medicine,
whether the new pain reliever is safe with the blood thinner, what a sibling needs to hear, and
when the insurance window closes. The information is spread across portals, pill bottles, and
group chats, and nothing connects it.

There are a lot of people doing this. In the United States alone, 63 million adults, nearly one
in four, provided ongoing care to someone with a complex medical condition or disability in the
past year ([AARP and National Alliance for Caregiving, *Caregiving in the U.S. 2025*](https://press.aarp.org/2025-07-24-New-Report-Reveals-Crisis-Point-for-Americas-63-million-Family-Caregivers)).
Leaving the hospital is also a risky time. In one prospective study, 19% of patients had an
adverse event after discharge, and about a third of those events were preventable
([Forster et al., *Annals of Internal Medicine*, 2003](https://pubmed.ncbi.nlm.nih.gov/12558354)).

KINSHIP is my attempt at the connecting layer. It is a LangGraph multi-agent system that keeps
reasoning about one person over weeks and months, through whatever channel that person has. I
built it for Kiroween's Skeleton Crew category, and I built it with Kiro.

## One spine, two apps

The Skeleton Crew brief asks for one foundation and two distinct apps. I picked two that share
almost no surface:

- **App A, the Family Caregiver Copilot**, for an adult daughter managing a parent's care
  remotely. It runs on web and WhatsApp, with weekly reflections and pre-appointment briefs.
- **App B, the Post-Discharge Continuity Navigator**, for patients recently discharged in Kenya
  and their community health workers. It runs on SMS, USSD, and a CHW web view, with day 7, 14,
  and 30 check-ins.

Underneath, both run the same graph. An inbound event (a message, a scheduled wake-up, or a
webhook) is routed, classified, and planned. Specialist workers then run in parallel, and each
one has its own verifier. A reflector compares recent data with the person's own baseline, an
escalation handler decides how urgent things are, and a human approves anything sent to a third
party. Finally a citation builder makes sure every sentence links to its source.

An app supplies its roster of workers, a persona, a knowledge base, a channel mix, a router, and
an escalation policy. About 85% of the backend Python (roughly 10,800 of 12,800 lines) is shared.
App A adds about 870 lines and App B about 1,100.

## The rule that shaped everything: cite it or drop it

The most important design decision was a single rule: every user-facing claim must cite an
event in the person's log, a recorded tool call, or a versioned knowledge-base document. Model
knowledge is not a source. If the only basis for a sentence is "the model knows this", the
sentence is not shown.

I wrote that rule as a Kiro steering file (`.kiro/steering/citation-policy.md`) with
`inclusion: always`, so it applied to every Kiro session in the repository. I wrote it as
numbered rules, each naming where it is enforced:

- At the **type level**, a `Claim` cannot be constructed without a citation.
- At the **verifier level**, every worker's verifier checks for uncited claims, unresolvable
  citations, and cross-subject references.
- At the **aggregator level**, claims whose citations do not resolve are dropped before
  rendering.
- At the **test level**, a property suite asserts that no rendering step removes a citation.

A companion steering file, `safety-rules.md`, says Kiro must stop and ask for a source before
writing any dose, threshold, danger sign, or eligibility rule. That constrained the demo in ways
I did not love. KINSHIP ships with no dose-range table and teaches in English only, because I had
no reviewed source for either. I think that is the right trade.

## The Kiro workflow

**Specs first.** `.kiro/specs/` holds 13 feature folders, each with requirements, design, and
tasks. The skeleton contract (six protocols: Worker, Verifier, Tool, Channel, MemoryBackend,
EscalationPolicy) was written and type-checked before any app code. When a worker and its
verifier disagreed, the spec settled which one was wrong.

**Steering for the rules that never change.** Six steering files: three always-on policies
(safety, citation, escalation), coding standards for Python files, and a persona per app. The
caregiver persona's "lead with the action, then the reason, then the sources" shows up directly
in the UI copy.

**Hooks for the edit loop.** Two Kiro IDE hooks run on save. One validates the spec folders.
The other runs strict Pyright on the skeleton contracts, because a type error there breaks both
apps.

**Custom agents.** `skeleton-architect` scaffolds a third app from a domain description without
touching the skeleton. `care-plan-reflector` and `verifier-critic` are reviewing personas for
drift findings and worker outputs.

**MCP.** The tool registry (RxNorm, MedlinePlus, WHO guidelines, Medicare rules, Twilio, Africa's
Talking, OCR, vector recall) is exposed as an MCP server, `kinship-tools`, for Kiro and other
clients.

**A validation pass after every phase.** I built in phases, and each one ended with Kiro's
validation subagent checking the result against the brief. It failed six of them, with real
findings, including a synchronous checkpointer that would have broken streaming.

## What property-based testing caught

The single most productive change was binding the Hypothesis property suites in `.kiro/pbt/` to
production code instead of reference models. Once they drove the real intent classifier,
workers, and citation builder, they falsified 11 properties. Each one was a real bug that unit
tests had missed:

- **"fit" inside "benefit".** "Fit" is a seizure synonym in the knowledge base, so a Medicare
  question raised an EMERGENCY. Matching now respects word boundaries, and short synonyms must end
  at a boundary too.
- **A double space.** "fast stroke  signs" was not escalated, because the classifier kept its own
  phrase list that had drifted from the knowledge base. There is now one shared screen.
- **The web channel was never screened.** Only SMS and WhatsApp were checked for red flags.
- **Idempotency collisions.** Two RxNorm lookups in one worker attempt shared a key, so the second
  medicine was silently never looked up.
- **Path traversal.** `kb://a_family_caregiver/../../../../README@1` resolved to the repository
  README. Document resolution also accepted any version.
- **A citation failure took down the whole turn** instead of dropping one claim.

All 11 are written up with their shrunk counterexamples in `.kiro/pbt/FINDINGS.md`.

## Lessons

1. **Steering works best as rules a test can check.** "Be careful with medical content" would not
   have survived dozens of sessions. "Claim.citations has min_length=1, enforced by these four
   layers" did.
2. **Bind properties to production code.** A property over a reference model only finds bugs in
   the model.
3. **A spec is a claim, and a test is evidence.** My two worst drift incidents were both spec text
   with no test behind it. The reflector spec said the baseline covers days 8 to 35, but the code
   read only events since the last reflection, so every weekly reflection after the first had no
   baseline. Unit tests ran one reflection, so they passed. Seeding three weeks of demo data
   exposed it. Now a regression test runs reflections a week apart.
4. **Do not call something a Kiro feature unless Kiro runs it.** I first filed KINSHIP's runtime
   scheduler manifests under `.kiro/hooks/`. They are product configuration, not Kiro hooks, and
   the validation pass caught it.
5. **Say what is not done.** The verifiers' independent LLM pass is still bound to a stub, and the
   MCP server was disabled in Kiro's settings for the whole build, so Kiro never used it while I
   was building. The write-up in the repository says so.

The code, specs, steering, and property suites are all in the repository, including the full
Kiro write-up at `docs/KIRO_WRITEUP.md`.

This post is part of the Kiroween 2026 hackathon. #KiroweenHackathon26
