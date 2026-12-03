# Requirements: deployment

No Dockerfile anywhere. Secrets only in platform secret stores.

## 1. Modal (primary API target)
`deploy/modal_app.py`: image from `pyproject.toml` and `uv.lock`, Tesseract, and the baked MiniLM
model; secrets from `modal.Secret.from_name("kinship-prod")` in each Modal environment
(`staging`, `main`); `min_containers=0`; memory snapshots for warm restores; one container while
SSE buffers and rate limits are per process.

## 2. Schedule
Cron hooks run from a Modal periodic function every 15 minutes (`kinship/api/cron.py`):
deterministic idempotency per fire time, turns run to completion or a HITL pause in that
container, and paused turns resume through the API from the shared Postgres checkpoint.

## 3. Fly.io (backup)
`deploy/fly.toml`: buildpacks (`heroku/builder:24`), release command for migrations and
checkpoint tables, one always-on machine running the in-process scheduler, `/health` checks.

## 4. Vercel (frontend)
`frontend/vercel.json` (Vercel reads it from the project Root Directory, `frontend`). Server environment
(`AUTH_SECRET`, `GITHUB_OAUTH_*`, `KINSHIP_API_URL`, `JWT_SECRET`, `JWT_ISSUER`, role lists) is
set in the Vercel project.

## 5. Database
Supabase Postgres with pgvector. Alembic is the source of truth; `deploy/supabase.sql` is
generated from it (`make supabase-sql`) and CI fails when it drifts. LangGraph checkpoint tables
are created by `python -m kinship.skeleton.checkpoint` at deploy time.

## 6. One command
`make deploy`: check credentials (names only), migrate Supabase, deploy Modal, deploy Vercel.

## 7. CI/CD
- `ci.yml` on every PR: ruff, generated SQL check, spec validation, pyright, unit, PBT,
  integration, frontend typecheck, lint, unit tests, build. Any failure fails the run.
- `deploy.yml` on merge to main: CI, then staging (`make deploy` and a smoke test), then
  production behind environment reviewers.
- `e2e.yml` nightly: Python and frontend Playwright suites against staging.
