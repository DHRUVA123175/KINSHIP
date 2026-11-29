/**
 * Server-only environment, validated once on first use.
 *
 * Validation is lazy so `next build` succeeds without secrets; the first request that needs a
 * value fails with a message naming the missing variables (never their values). Values still
 * containing a `.env.example` placeholder are treated as missing, matching the backend.
 */
import "server-only";

import { z } from "zod";

const PLACEHOLDER = /replace-me|replace-with/;

const secret = (minBytes: number) =>
  z
    .string()
    .refine((value) => !PLACEHOLDER.test(value), "is still a placeholder")
    .refine((value) => new TextEncoder().encode(value).length >= minBytes, {
      message: `must be at least ${minBytes} bytes`,
    });

const idList = z
  .string()
  .optional()
  .transform((value) =>
    new Set(
      (value ?? "")
        .split(",")
        .map((item) => item.trim())
        .filter((item) => /^\d+$/.test(item)),
    ),
  );

const serverEnvSchema = z.object({
  AUTH_URL: z.url().default("http://localhost:3000"),
  KINSHIP_API_URL: z.url().default("http://127.0.0.1:8000"),
  JWT_SECRET: secret(32),
  JWT_AUDIENCE: z.string().min(1).default("kinship-api"),
  JWT_ISSUER: z.string().min(1).optional(),
  KINSHIP_ADMIN_GITHUB_IDS: idList,
  KINSHIP_CHW_GITHUB_IDS: idList,
});

export type ServerEnv = z.infer<typeof serverEnvSchema> & { jwtIssuer: string };

let cached: ServerEnv | undefined;

export class ServerConfigError extends Error {
  override name = "ServerConfigError";
}

export function serverEnv(): ServerEnv {
  if (cached) return cached;
  const parsed = serverEnvSchema.safeParse(process.env);
  if (!parsed.success) {
    const names = [...new Set(parsed.error.issues.map((issue) => issue.path.join(".")))];
    throw new ServerConfigError(`Invalid or missing server environment: ${names.join(", ")}`);
  }
  cached = {
    ...parsed.data,
    KINSHIP_API_URL: parsed.data.KINSHIP_API_URL.replace(/\/+$/, ""),
    jwtIssuer: parsed.data.JWT_ISSUER ?? parsed.data.AUTH_URL.replace(/\/+$/, ""),
  };
  return cached;
}
