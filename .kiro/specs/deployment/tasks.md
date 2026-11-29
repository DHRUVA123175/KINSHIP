# Tasks: deployment

- [x] Modal app with snapshots, scale to zero, and the periodic cron function.
- [x] Fly.io backup config without a Dockerfile.
- [x] Vercel config; Supabase SQL rendered from Alembic with a CI drift check.
- [x] `make deploy`, `ci.yml`, `deploy.yml`, `deploy-environment.yml`, `e2e.yml`.
- [x] Python and frontend Playwright E2E suites.
- [ ] Create the staging and production accounts, environments, and secrets, then run the first
      deploy and the first nightly E2E (needs the owners' credentials).
- [ ] Shared broker for SSE and rate limits so the API can run more than one container.
