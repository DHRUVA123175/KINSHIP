# KINSHIP demo video script (3:00)

Target length 2:55, so there is 5 seconds of slack under the 3-minute limit. Narration is timed
at 150 words per minute (2.5 words per second). The word count for each beat is in its heading,
and every beat stays under its budget.

Everything on screen is synthetic demo data from `make seed-demo` (`scripts/seed_demo.py`). Say
so once, on screen, at 0:15. The script uses only screens the seeded app shows; the
pre-recording checks at the end list what to confirm before filming.

Sarah is the caregiver persona for this video. In the seeded data, her mother is Ruth Alvarez.

---

## 0:00 to 0:15. Hook (32 words)

**Screen:** black, then a cluttered desk: sticky notes, pill organizer, three phone group chats
(stock or self-shot footage with no third-party logos). Cut to the KINSHIP dashboard at 0:12.

**Narration:**
> Meet Sarah. Her mom has dementia. She coordinates six specialists, nine medicines, and three
> siblings. This is what her care looks like today. Now this is what it looks like with KINSHIP.

**Lower third at 0:12:** "All people and data in this video are synthetic."

## 0:15 to 0:45. App A: a live turn (63 words)

**Screen:** dashboard, then click **Ruth Alvarez**. Pause one second on the 9-item medication
card. Type "Help me draft an update for my brothers about this week." and press **Start**. The
live viewer shows each pipeline step (Receive to Record) turning green, the Family comms card,
the verifier passing, and the source tags. The review dialog opens. Click **Approve and send**.

**Narration:**
> Sarah asks one question. KINSHIP plans which specialists to run, and you watch them work live.
> Each specialist has its own verifier that checks every claim before Sarah sees it. Every
> sentence links to its source: an event, a tool call, or a reviewed guideline. And nothing goes
> to her brothers until she approves it. Messages to other people are always drafts first.

## 0:45 to 1:15. Reflection archive: drift detection (66 words)

**Screen:** Ruth's **Reflections** tab. Show the trend chart, then the three weekly reflections.
Zoom on the confusion finding: **SIGNAL**, with its source tags. Click one tag to open the
caregiver's logged entry. Then show the **Audit trail** tab: each reflection, the escalation,
and Sarah's approval. End on the neurology appointment event.

**Narration:**
> Every week, KINSHIP compares the last seven days with Ruth's own baseline from the month
> before. Sarah logs evening confusion. Three weeks running, the rise is classified as a signal,
> not noise, and every number cites the entries behind it. The escalation waited for Sarah's
> approval, and it is in the audit trail. Her neurology visit is next week, and the trend is
> ready for it.

## 1:15 to 1:45. App B: a community health worker in Kenya (65 words)

**Screen:** sign in as the CHW account. Open **James Otieno**, discharged 7 days ago from Kisumu
County Referral Hospital. Open the discharge-note turn: parsed medicines, the teach-back lesson
and question, and the CHW briefing. Then open the dose-report turn: Adherence monitor shows the
**declining** trend and the **missed dose** flag. End on the briefing's "Ask about" list.

**Narration:**
> Same skeleton, different product. James went home from hospital in Kisumu a week ago. KINSHIP
> parsed his discharge note, taught him his medicines in plain language, and asked him to explain
> them back. He passed. He also reported a missed dose, and the adherence monitor flagged it,
> citing his message. Before tomorrow's visit, his health worker sees all of it, with sources,
> on a phone.

## 1:45 to 2:15. How Kiro built it (62 words)

**Screen:** Kiro IDE. Spend about 5 seconds on each:
1. `.kiro/specs/` with 13 folders; open `reflector-drift-detection/requirements.md` at the
   baseline rule.
2. `.kiro/steering/citation-policy.md`, rule 1.
3. `.kiro/hooks/`; save a spec file and show the hook running.
4. `.kiro/agents/`; invoke `verifier-critic` on a fixture.
5. `.kiro/pbt/FINDINGS.md`, scrolling the 11 rows.
6. `.kiro/settings/mcp.json` with `kinship-tools`.

**Narration:**
> We built KINSHIP in Kiro, spec first. Thirteen specs defined every contract before the code.
> Steering turned our citation and safety rules into rules Kiro followed in every session. Hooks
> check specs and contracts on save. Custom agents review outputs adversarially. And property
> tests, run against production code, found eleven real bugs, like the word "fit" inside
> "benefit" triggering a seizure emergency.

## 2:15 to 2:45. The skeleton thesis (60 words)

**Screen:** split view: `kinship/apps/a_family_caregiver/` and `kinship/apps/b_post_discharge/`
side by side, then zoom out to `kinship/skeleton/`. Overlay: "Shared: about 10,800 lines (85%).
App A: about 870. App B: about 1,100."

**Narration:**
> Here is the thesis. An app is a roster, a persona, a knowledge base, channels, and an
> escalation policy. That is all. The graph, memory, verifiers, citations, human review,
> scheduler, and API are shared. About eighty-five percent of the backend is one skeleton. A
> family copilot in the US and a discharge navigator in Kenya run on the same spine.

## 2:45 to 2:55. Call to action (25 words)

**Screen:** title card with the repository URL, the live demo URL, and the KINSHIP logo.

**Narration:**
> KINSHIP. Care that remembers, and shows its sources. The code, the specs, and a live demo are
> linked below. Built with Kiro for Kiroween 2026.

---

## Timing check

| Beat | Window | Seconds | Word budget | Words |
|---|---|---|---|---|
| Hook | 0:00 to 0:15 | 15 | 37 | 32 |
| App A live turn | 0:15 to 0:45 | 30 | 75 | 63 |
| Reflections | 0:45 to 1:15 | 30 | 75 | 66 |
| App B | 1:15 to 1:45 | 30 | 75 | 65 |
| Kiro | 1:45 to 2:15 | 30 | 75 | 62 |
| Skeleton | 2:15 to 2:45 | 30 | 75 | 60 |
| Call to action | 2:45 to 2:55 | 10 | 25 | 25 |
| **Total** | | **175** | **437** | **373** |

At 150 words per minute the narration takes about 2:29, which leaves room for pauses while
screens load. The call to action uses its full budget, so do not add words there.

## Before recording

1. Run `make seed-demo` with your own GitHub ids (README, "Demo data"), and add the CHW id to
   `KINSHIP_CHW_GITHUB_IDS`.
2. Rehearse each beat against the seeded stack and confirm every screen named above appears as
   described. Re-time with a stopwatch, because the exact length depends on your speaking pace.
3. Check the review dialog in beat 2. In local runs it has shown "The family-communications
   worker prepared a draft for human approval" instead of the draft text. Fix that or film a run
   that shows the real draft, because the beat says Sarah approves the message itself.
4. Do not claim Swahili teach-back. The health educator teaches in English and flags other
   languages as "translation needed" until a reviewed translation exists.
5. Use no copyrighted music and no third-party logos (hackathon rule). Upload to YouTube as
   public and put the link in the README and on Devpost.
