/**
 * Auth.js (NextAuth v5) configuration: GitHub OAuth, encrypted JWT sessions, and helpers.
 *
 * The session stores only the GitHub numeric id, login, display name, and avatar URL. API
 * authorization does not trust the session for roles: `mintApiToken` derives them from server
 * allow-lists on every backend call.
 */
import "server-only";

import NextAuth from "next-auth";
import GitHub from "next-auth/providers/github";
import { redirect } from "next/navigation";
import { cache } from "react";

import { serverEnv } from "@/lib/env";
import { rolesFor, type ApiRole } from "@/lib/roles";

const SESSION_MAX_AGE_SECONDS = 8 * 60 * 60;

export const { handlers, auth, signIn, signOut } = NextAuth({
  providers: [
    GitHub({
      clientId: process.env.GITHUB_OAUTH_CLIENT_ID,
      clientSecret: process.env.GITHUB_OAUTH_CLIENT_SECRET,
      authorization: { params: { scope: "read:user" } },
    }),
  ],
  session: { strategy: "jwt", maxAge: SESSION_MAX_AGE_SECONDS },
  pages: { signIn: "/login", error: "/login" },
  trustHost: true,
  callbacks: {
    jwt({ token, account, profile }) {
      if (account?.provider === "github" && profile) {
        token.githubId = String(profile.id);
        token.login = typeof profile.login === "string" ? profile.login : undefined;
      }
      return token;
    },
    session({ session, token }) {
      if (typeof token.githubId === "string") {
        session.user.githubId = token.githubId;
        session.user.login = typeof token.login === "string" ? token.login : undefined;
      }
      return session;
    },
  },
});

export type AppUser = {
  githubId: string;
  login: string | undefined;
  name: string | null;
  image: string | null;
  roles: ApiRole[];
};

/** The signed-in user for this request, or null. Memoized per request. */
export const currentUser = cache(async (): Promise<AppUser | null> => {
  const session = await auth();
  const githubId = session?.user?.githubId;
  if (!session?.user || !githubId) return null;
  const env = serverEnv();
  return {
    githubId,
    login: session.user.login,
    name: session.user.name ?? null,
    image: session.user.image ?? null,
    roles: rolesFor(githubId, { admins: env.KINSHIP_ADMIN_GITHUB_IDS, chws: env.KINSHIP_CHW_GITHUB_IDS }),
  };
});

/** The signed-in user, redirecting to /login when there is none. */
export async function requireUser(): Promise<AppUser> {
  const user = await currentUser();
  if (!user) redirect("/login");
  return user;
}
