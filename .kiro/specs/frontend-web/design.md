# Design: frontend-web

## Data flow
- `lib/api.ts`: zod schemas mirroring `kinship/api/schemas.py`, one typed client factory, and the
  `ApiRequestError` envelope. `browserApi` targets the proxy.
- `lib/server-api.ts`: per-request context (user, server API client, QueryClient).
- `lib/queries.ts`: query option factories shared by `fetchQuery` on the server and `useQuery` in
  the browser; pages pass `dehydrate(queryClient)` to client islands.
- `lib/sse.ts`: WHATWG event-stream parser, event validation, one-connection reader, reconnecting
  session with backoff.
- `lib/store.ts`: Zustand store and the pure `reduceTurn` reducer; `stageStates` derives the
  pipeline view.
- `lib/turn-audit.ts`: per-worker detail from the turn audit and the seed state for finished turns.

## Security headers
CSP with `connect-src 'self'` and `form-action 'self' https://github.com`, frame denial, nosniff,
strict referrer, permissions policy, and HSTS in production. zod runs jitless so no `eval` is
attempted.

## Backend additions made for the frontend
`GET /v1/subjects/{id}/turns`, the `tail` parameter on subject audit, and citation resolution
(see api-backend requirements 3.10).
