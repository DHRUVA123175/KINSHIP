/**
 * Same-origin proxy from the browser to the FastAPI backend.
 *
 * The browser calls `/api/proxy/v1/...` with its Auth.js session cookie. This handler checks the
 * session, mints a 5-minute API token on the server, and forwards the request to
 * `KINSHIP_API_URL`. The browser never sees an API token and never needs CORS.
 *
 * Guards:
 * - Only `v1/...` and `health` paths; webhooks and the backend's own cookie-session routes are
 *   not reachable from the browser. Path segments are restricted to a safe character set.
 * - Unsafe methods require a same-origin `Origin` (and `Sec-Fetch-Site` when sent), which is the
 *   CSRF defense for the SameSite=Lax session cookie.
 * - Request bodies are capped at 64 KiB. Only an allow-list of headers is forwarded each way;
 *   cookies are never forwarded to the backend.
 * - Responses stream through unbuffered, so SSE works end to end.
 */
import { type NextRequest } from "next/server";

import { mintApiToken } from "@/lib/api-token";
import { auth } from "@/lib/auth";
import { serverEnv, ServerConfigError } from "@/lib/env";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 64 * 1024;
const SEGMENT = /^[A-Za-z0-9._~:-]{1,200}$/;
const BLOCKED_PREFIXES = ["v1/webhooks", "v1/auth/callback", "v1/auth/logout"];
const FORWARD_REQUEST_HEADERS = ["accept", "content-type", "idempotency-key", "last-event-id", "x-request-id"];
const FORWARD_RESPONSE_HEADERS = ["content-type", "retry-after", "x-request-id", "cache-control"];
const UNSAFE = new Set(["POST", "PATCH", "PUT", "DELETE"]);

type Context = { params: Promise<{ path: string[] }> };

function envelope(status: number, code: string, message: string, headers: HeadersInit = {}): Response {
  return Response.json(
    { error: { code, message, request_id: crypto.randomUUID() } },
    { status, headers: { "Cache-Control": "no-store", ...headers } },
  );
}

function sameOrigin(request: NextRequest): boolean {
  const site = request.headers.get("sec-fetch-site");
  if (site && site !== "same-origin") return false;
  const origin = request.headers.get("origin");
  if (!origin) return false;
  const allowed = new Set([request.nextUrl.origin, new URL(serverEnv().AUTH_URL).origin]);
  return allowed.has(origin);
}

async function forward(request: NextRequest, context: Context): Promise<Response> {
  const { path } = await context.params;
  const joined = path.join("/");
  const validPath =
    path.length > 0 &&
    path.every((segment) => SEGMENT.test(segment) && segment !== "." && segment !== "..") &&
    (path[0] === "v1" || joined === "health") &&
    !BLOCKED_PREFIXES.some((prefix) => joined === prefix || joined.startsWith(`${prefix}/`));
  if (!validPath) return envelope(404, "not_found", "Resource not found.");

  let env: ReturnType<typeof serverEnv>;
  try {
    env = serverEnv();
  } catch (error) {
    if (error instanceof ServerConfigError) {
      console.error("proxy_config_error", error.message);
      return envelope(503, "frontend_not_configured", "The service is not configured.");
    }
    throw error;
  }

  const session = await auth();
  const githubId = session?.user?.githubId;
  if (!githubId) return envelope(401, "not_authenticated", "Sign in to continue.");

  const method = request.method.toUpperCase();
  if (UNSAFE.has(method) && !sameOrigin(request)) {
    return envelope(403, "origin_not_allowed", "The request origin is not allowed.");
  }

  let body: ArrayBuffer | undefined;
  if (UNSAFE.has(method)) {
    const declared = Number(request.headers.get("content-length") ?? "0");
    if (declared > MAX_BODY_BYTES) return envelope(413, "payload_too_large", "The request body is too large.");
    body = await request.arrayBuffer();
    if (body.byteLength > MAX_BODY_BYTES) {
      return envelope(413, "payload_too_large", "The request body is too large.");
    }
  }

  const headers = new Headers();
  for (const name of FORWARD_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  headers.set("authorization", `Bearer ${await mintApiToken(githubId)}`);

  const target = new URL(`${env.KINSHIP_API_URL}/${path.map(encodeURIComponent).join("/")}`);
  target.search = request.nextUrl.search;

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method,
      headers,
      body,
      signal: request.signal,
      cache: "no-store",
      redirect: "manual",
    });
  } catch (error) {
    if (request.signal.aborted) return new Response(null, { status: 499 });
    console.error("proxy_upstream_unreachable", error instanceof Error ? error.name : "unknown");
    return envelope(502, "upstream_unavailable", "The care service could not be reached.");
  }

  const responseHeaders = new Headers();
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) responseHeaders.set(name, value);
  }
  if ((upstream.headers.get("content-type") ?? "").startsWith("text/event-stream")) {
    responseHeaders.set("cache-control", "no-cache, no-transform");
    responseHeaders.set("x-accel-buffering", "no");
    responseHeaders.set("connection", "keep-alive");
  } else if (!responseHeaders.has("cache-control")) {
    responseHeaders.set("cache-control", "no-store");
  }
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}

export const GET = forward;
export const POST = forward;
export const PATCH = forward;
