# Kiroween 2026 submission checklist

Source: the official rules at https://kiroween.devpost.com/rules ("Project Requirements" and
"Submission Requirements"). Status as of the final fix pass:

- **PASS**: done and checked in this repository.
- **PENDING**: needs an action only the entrant can take (accounts, publishing, the Devpost form).
- **FAIL**: not met, and needs a fix before submitting.

## Required

| # | Requirement | Status | Evidence or next step |
|---|---|---|---|
| 1 | A working application built with Kiro (IDE, CLI, Web, or Crew), in one category | PASS | Built in Kiro IDE; category Skeleton Crew. 237 tests pass locally, including 22 property tests. |
| 2 | Skeleton Crew: two separate folders for the two applications | PASS | `kinship/apps/a_family_caregiver/` and `kinship/apps/b_post_discharge/`, on the shared `kinship/skeleton/`. The web frontend is one Next.js app that serves both. |
| 3 | URL to the functional application, plus login instructions if needed | FAIL | Not deployed yet. Set the GitHub environment and Modal secrets (README, "Deploy"), run `make deploy`, test the live URL end to end, then replace `<INSERT_VERCEL_URL>` and `<INSERT_MODAL_URL>` in the README. |
| 4 | Login credentials and instructions in the Devpost form | PENDING | Sign-in is GitHub OAuth only, so there is no email and password to share. Write "Sign in with any GitHub account" in the form. Seeded demo people are visible only to the accounts passed to `scripts/seed_demo.py`, so a judge's own account starts empty. Decide before submitting whether that is acceptable. |
| 5 | Text description of features and functionality | PENDING | Draft from the README overview and `docs/KIRO_WRITEUP.md`, then paste it into Devpost. |
| 6 | Demo video under 3 minutes, public on YouTube, showing the app running, with no unlicensed music or third-party trademarks | PENDING | Script: `docs/DEMO_VIDEO_SCRIPT.md` (373 narration words, about 2:29 at 150 words per minute, inside a 2:55 cut). Record it, upload it as public, and replace `<INSERT_YOUTUBE_URL>`. |
| 7 | Public GitHub repository (not GitLab or Bitbucket) with all source, assets, and instructions | PENDING | No git remote exists yet. Create the GitHub repo, push `main`, and make it public. |
| 8 | Open source license detectable in the repository's About section | PENDING | `LICENSE` is Apache 2.0 (PASS in the repo). GitHub shows it in About once the repo is public. Check after pushing. |
| 9 | `/.kiro` at the repository root, not in `.gitignore` | PASS | 59 tracked files under `.kiro/`; `git check-ignore .kiro` matches nothing. |
| 10 | Write-up on how Kiro was used (IDE/CLI/Web/Crew, custom agents, hooks, specs, steering, MCP, PBT, powers) | PASS | `docs/KIRO_WRITEUP.md` (about 2,700 words, all eight topics). Confirm section 1 before submitting: it says only Kiro IDE was used. |
| 11 | Category and bonus categories selected | PENDING | Category: Skeleton Crew. Bonus: Best Demo, Bonus Blog, Social Blitz, plus any you qualify for (rows 15 to 17). |
| 12 | New project; disclose pre-existing code | PENDING | Confirm the project started during the submission period. List frameworks and libraries (LangGraph, FastAPI, Next.js, shadcn/ui components) as standard resources. |
| 13 | Authorized use of third-party APIs | PENDING | RxNav, MedlinePlus, and WHO pages are public. Twilio, Africa's Talking, Anthropic or OpenAI, Langfuse, Sentry, Modal, Vercel, and Supabase run under your own accounts and their terms. |

## Bonus prizes

| # | Prize | Status | Next step |
|---|---|---|---|
| 14 | Bonus Blog | PENDING | `docs/BONUS_BLOG.md` (about 1,290 words, says it is part of Kiroween 2026). Publish it on Dev.to, Medium, or Hashnode during the submission period and add the URL to Devpost. |
| 15 | Social Blitz | PENDING | `docs/SOCIAL_POST.md`; the post starts with `#KiroweenHackathon26`. Post on X or LinkedIn during the submission period, then add the URL. |
| 16 | Best Demo | PENDING | Depends on the video (row 6). |
| 17 | Best Student, Best Startup, Ghost of Kiroween Past, Best Kiro Crew App | PENDING | Only if eligible. Student needs proof of enrollment, Startup needs founder status and a website, Ghost needs a Kiroween 2025 registration, and Kiro Crew needs a Crew app (KINSHIP is not one). |

## Engineering items still open from the audit

These do not break a rule, but they affect what judges see.

| Item | Status | Detail |
|---|---|---|
| MCP server enabled in `.kiro/settings/mcp.json` | FAIL | Still `"disabled": true`. Kiro's permission rules block the agent from writing under `.kiro/settings/`, so change line 22 to `false` by hand. The server also exposes `twilio_send` and `ussd_session`; they are not auto-approved, but filtering them out of the editor-facing server is safer. |
| Verifier independent LLM pass | FAIL | Bound to a stub model that always answers "pass" (`kinship/apps/*/config.py`). Audit sub-phase S2.1. |
| HITL interrupt kinds | FAIL | An urgent drift escalation pauses as `PlanApproval`, not `EscalationConfirmation`, and its summary lists 35 source codes. Audit sub-phase S2.3. |
| Review dialog shows the draft | FAIL | The App A approval dialog has shown a generic sentence instead of the family update text. The demo video's App A beat depends on it. |
| Pre-visit CHW briefing content | FAIL | A briefing requested without a new discharge note lists recent event types ("Recent user_turn event") instead of concerns. The discharge-day briefing is fine. |
| Teach-back in Swahili | Not planned | Needs reviewed Swahili content and a reviewer. The educator flags "translation needed" for non-English locales. The video script does not claim Swahili. |
| LangGraph checkpoint warnings | Open | Resuming from a checkpoint logs "Deserializing unregistered type" for KINSHIP models. LangGraph says a future version will block this. Register the types in `allowed_msgpack_modules` before upgrading LangGraph. |
| Reflector baseline window | PASS | Fixed in this pass. Weekly reflections now compare against days 8 to 35, per the spec. Regression test: `tests/unit/test_reflector.py`. |
| Demo seed data | PASS | `make seed-demo` creates 2 users, 6 people, and about 260 events by running the real graph. Running it twice changes nothing (`tests/integration/test_seed_demo.py`). |
