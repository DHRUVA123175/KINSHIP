/**
 * Server-side API access for Server Components.
 *
 * `getServerContext` authenticates the request (redirecting to /login), builds an API client that
 * calls the backend directly with a freshly minted token, and returns a per-request TanStack
 * QueryClient. Pages fetch through `queryClient.fetchQuery(...)` with the shared query options in
 * lib/queries.ts and pass `dehydrate(queryClient)` to client islands, so the browser starts with a
 * warm cache under the same keys.
 */
import "server-only";

import { QueryClient } from "@tanstack/react-query";
import ky from "ky";
import { cache } from "react";

import { createApiClient, HTTP_DEFAULTS, type ApiClient } from "@/lib/api";
import { mintApiToken } from "@/lib/api-token";
import { requireUser, type AppUser } from "@/lib/auth";
import { serverEnv } from "@/lib/env";

export type ServerContext = { user: AppUser; api: ApiClient; queryClient: QueryClient };

/** One clock reading per request, so every relative time on a page agrees. */
export const requestTime = cache((): number => Date.now());

export const getServerContext = cache(async (): Promise<ServerContext> => {
  const user = await requireUser();
  const http = ky.create({
    ...HTTP_DEFAULTS,
    prefix: serverEnv().KINSHIP_API_URL,
    hooks: {
      beforeRequest: [
        async ({ request }) => {
          request.headers.set("Authorization", `Bearer ${await mintApiToken(user.githubId)}`);
        },
      ],
    },
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { staleTime: 30_000, retry: false } },
  });
  return { user, api: createApiClient(http), queryClient };
});
