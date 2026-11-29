# Requirements: frontend-web

Next.js 16 App Router frontend for App A (family caregiver) and the App B web view. Code:
`frontend/`. Voice follows `.kiro/steering/persona-family-caregiver.md` and `persona-chw.md`.

## 1. Stack
Next.js 16, React 19, TypeScript 5 (strict, `noUncheckedIndexedAccess`), Tailwind 4 with
`tailwind.config.ts` theme tokens, shadcn/ui (radix-ui), Auth.js v5 (GitHub OAuth), TanStack Query,
Zustand, zod, ky, next-themes, recharts. `npm run lint`, `npm run typecheck`, `npm test`, and
`npm run build` pass.

## 2. Auth and API access
1. Sign-in is GitHub OAuth through Auth.js with encrypted JWT sessions. Protected pages call
   `requireUser()` and redirect to `/login`.
2. The browser never holds an API token. Server Components call the backend directly, and browser
   calls go through `/api/proxy/v1/...`. Both mint a 5-minute HS256 token (`sub = github:<id>`,
   roles from server allow-lists) with the backend's `JWT_SECRET`.
3. The proxy forwards only `v1/...` and `health` (never webhooks or the backend's cookie-session
   routes), requires a same-origin `Origin` for unsafe methods, caps bodies at 64 KiB, forwards an
   allow-list of headers, never forwards cookies, and streams responses unbuffered.

## 3. Pages
`/` (redirect), `/login`, `/dashboard`, `/subjects/new`, `/subjects/[id]`,
`/subjects/[id]/turns/[turnId]`, `/subjects/[id]/reflections`, `/subjects/[id]/audit`, `/settings`,
`/offline`. Server Components by default; client islands only for interactivity and streaming.

## 4. Live turn viewer
Consumes `GET /v1/turns/{id}/stream` with `fetch` streaming, resumes with `Last-Event-ID`, and
reduces events in one pure reducer (`lib/store.ts`). It shows pipeline stages, worker cards with
tool calls and output, verifier attempts and retries, the streamed answer with inline citation
chips, a numbered source list, a HITL dialog offering exactly the interrupt's options, and the raw
event log. A finished turn is server-rendered from its audit.

## 5. Citations
Every citation chip opens its source through `GET /v1/subjects/{id}/citations/resolve`. Chip codes
match the backend `citation_code`, so web, SMS, and USSD show the same reference.

## 6. Quality bars
WCAG AA (semantic landmarks, labelled controls, keyboard operable, live regions, reduced motion),
mobile-first with no horizontal overflow at 390 px, dark and light themes, skeleton loading states,
error boundaries with retry, and a service worker that caches only the offline shell and build
assets (never pages or API responses). Lighthouse 90 or more on performance, accessibility, and
best practices for every page and on SEO for public pages; signed-in pages are `noindex`.
