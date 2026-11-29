/**
 * Mints the short-lived API JWT the backend verifies (kinship/api/security.py `JwtVerifier`).
 *
 * The browser never receives this token: it is created on the Next.js server for each backend
 * call (server components and the /api/proxy route) from the Auth.js session. Claims: `sub`
 * (`github:<id>`), `roles`, `iss`, `aud`, `iat`, `exp` (5 minutes), and a random `jti`.
 */
import "server-only";

import { SignJWT } from "jose";

import { serverEnv } from "@/lib/env";
import { rolesFor } from "@/lib/roles";

export const API_TOKEN_TTL_SECONDS = 300;

export async function mintApiToken(githubId: string): Promise<string> {
  const env = serverEnv();
  const roles = rolesFor(githubId, {
    admins: env.KINSHIP_ADMIN_GITHUB_IDS,
    chws: env.KINSHIP_CHW_GITHUB_IDS,
  });
  const now = Math.floor(Date.now() / 1000);
  return new SignJWT({ roles })
    .setProtectedHeader({ alg: "HS256", typ: "JWT" })
    .setSubject(`github:${githubId}`)
    .setIssuer(env.jwtIssuer)
    .setAudience(env.JWT_AUDIENCE)
    .setIssuedAt(now)
    .setExpirationTime(now + API_TOKEN_TTL_SECONDS)
    .setJti(crypto.randomUUID())
    .sign(new TextEncoder().encode(env.JWT_SECRET));
}
