# What the property suites found (Phase 8)

Each entry is a production bug that a property falsified while the suites were being bound to
production code. Every one was fixed in the code, not by weakening the property. Shrunk
counterexamples are quoted as Hypothesis reported them (synthetic data only).

| # | Property | Shrunk counterexample | Bug | Fix |
|---|---|---|---|---|
| 1 | triage P1 | `"fast stroke  signs"` on SMS | The intent classifier's red-flag screen used its own hard-coded list, not the KB, so the KB synonym `FAST stroke signs` was never routed to escalation. A double space also defeated plain substring matching in the triage worker. | One shared KB screen (`kinship/skeleton/knowledge/red_flags.py`) with whitespace and case normalization (`matching.py`), used by the classifier, both triage workers, and both verifiers. |
| 2 | triage P1 | `"fIT"` on the web channel | The classifier pre-screened only SMS and WhatsApp. A red flag typed into the web app was planned as an ordinary turn, and the default planner sent it to the benefits worker. | The screen runs on every channel and attaches cited `EscalationSignal`s at the KB rule level, so the escalation handler always has evidence. Before, an `escalate` intent with no signal produced an empty reply. |
| 3 | triage P3 | `"pressure in chest"`, worker output forced to `routine` | The App A triage verifier kept a separate phrase list, so a worker that missed this KB red flag passed verification silently. The App B verifier had the same drift. | Verifiers use the KB table and the same source event as the worker, and require the escalation signal, not only the label. |
| 4 | triage P2 | `"benefit"` | `"fit"` (a KB synonym for seizure) matched inside "benefit", so a Medicare question raised an EMERGENCY. | Phrase matching starts at a word boundary, and synonyms shorter than five characters must also end at one. Scripts written without spaces (CJK) are exempt. |
| 5 | med-safety M1, M5 | two medicines, both `"1mg"` | Every call to the same tool in one worker attempt shared an idempotency key, so the second RxNorm lookup silently replayed the first lookup's record. With two medicines, the second was never looked up. | The idempotency key includes a digest of the call arguments (`WorkerBase._call_tool`). |
| 6 | med-safety M1 | profile list `syndrug-0`, `syndrug-1` | The worker read medicines only from the message payload. It ignored the list the caregiver keeps in the profile, which is what the web app saves. | The worker reads the profile and the message, looks up each medicine, and returns structured interaction, duplicate, and dose findings. |
| 7 | med-safety M4, M5 | any list | No duplicate-therapy or dose-range checks existed. | KB-driven checks in `kinship/apps/a_family_caregiver/medications.py`. Dose ranges load from `dose_ranges.yaml` once a reviewed, sourced table is added; none ships today. |
| 8 | teach-back T1 | one medicine, reply on the next turn | The educator re-derived its lesson from the latest discharge-parser result. On the reply turn it found none in the event window and fell back to `insufficient_data` mid-session. | The session stores what it taught, and replies are scored against that lesson. |
| 9 | teach-back T2 | any plan | The explanation never contained the medicines or schedule the reply was scored on. Replies were also matched against the rubric's instructions ("explain when it will be taken") rather than against answers. | Lessons are built from the cited plan, and scoring checks the facets the explanation teaches. T2 proves that repeating the explanation passes. |
| 10 | citation C1 to C5 | any claim with one unresolvable citation | The citation builder raised `CitationUnresolvedError` and failed the turn instead of dropping the claim. Tool-call citations to another subject's records resolved. | Unresolved claims are dropped and logged as `CITATION_UNRESOLVED`. Tool calls must belong to the subject, and documents must be in the subject's app namespace. |
| 11 | citation C1 | `kb://a_family_caregiver/benefits/phase3@999#part-a`, `kb://a_family_caregiver/../../../../README@1` | Document resolution accepted any version, and `..` segments could read files outside the knowledge base (the repository README resolved). | URIs are parsed strictly. The path must stay inside the app's KB directory, and the version must match the document's `<!-- version:N -->` marker. |

Found while writing the property harness (not by a property):

- `KBLoader`'s class-level cache was keyed by document only, so loaders over different roots
  shared entries. It is now keyed by root as well.
- A unit test written alongside the scheduler-window change found that APScheduler 3 numbers
  weekdays from Monday. The `weekly-reflection` hook (`0 18 * * 0`, meaning Sunday) fired on
  Mondays. Day-of-week values are now translated (`kinship/skeleton/scheduler.py`,
  `cron_trigger`).

The failing runs are logged in `var/pbt-*-before.log` on the machine that ran them. These logs
are not kept in the repository.
