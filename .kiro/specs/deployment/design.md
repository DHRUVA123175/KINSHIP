# Design: deployment

- Staging and production are separate GitHub environments, Modal environments, Vercel projects,
  and Supabase projects, with the same secret names in each. `deploy-environment.yml` is reused
  for both, so staging exercises exactly what production will run.
- E2E sign-in: GitHub's login page cannot be automated without a real account and its 2FA. The
  suites check the OAuth handshake up to GitHub (authorize URL, client id, callback), then sign in
  with an Auth.js session cookie encrypted with the staging `AUTH_SECRET` held only by the
  staging CI environment. No test-only login route exists in the application.
- The App B E2E needs no special staging flags. The App A E2E pauses because family-update
  drafts always require the caregiver's approval.
