#!/usr/bin/env node
// Mints an Auth.js session cookie for the E2E test user and prints it as JSON.
//
// GitHub's own login page cannot be automated without a real account and its 2FA, so the E2E
// suites verify the OAuth handshake up to GitHub (authorize URL, client id, callback), then sign
// in with a session cookie encrypted with the target environment's AUTH_SECRET. Holding that
// secret is equivalent to server access; it lives only in the staging CI environment.
//
// Env: E2E_WEB_URL (target), E2E_AUTH_SECRET (that deployment's AUTH_SECRET),
//      E2E_GITHUB_ID (synthetic numeric id; listed in KINSHIP_ADMIN_GITHUB_IDS on staging).
import { encode } from "next-auth/jwt";

const webUrl = process.env.E2E_WEB_URL ?? "http://localhost:3000";
const secret = process.env.E2E_AUTH_SECRET;
const githubId = process.env.E2E_GITHUB_ID ?? "990001";
if (!secret) {
  console.error("E2E_AUTH_SECRET is not set");
  process.exit(2);
}
const secure = webUrl.startsWith("https://");
const name = secure ? "__Secure-authjs.session-token" : "authjs.session-token";
const now = Math.floor(Date.now() / 1000);
const value = await encode({
  secret,
  salt: name,
  maxAge: 3600,
  token: {
    sub: githubId,
    githubId,
    login: "kinship-e2e",
    name: "KINSHIP E2E",
    picture: null,
    email: null,
    iat: now,
    exp: now + 3600,
  },
});
process.stdout.write(JSON.stringify({ name, value, url: webUrl, secure }));
