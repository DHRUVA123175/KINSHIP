/** Signs the E2E browser context in (see mint-session.mjs for why and how). */
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import type { BrowserContext, Page } from "@playwright/test";
import { expect } from "@playwright/test";

const SCRIPT = fileURLToPath(new URL("./mint-session.mjs", import.meta.url));

export async function signIn(context: BrowserContext): Promise<void> {
  const cookie = JSON.parse(execFileSync(process.execPath, [SCRIPT], { encoding: "utf8" })) as {
    name: string;
    value: string;
    url: string;
    secure: boolean;
  };
  await context.addCookies([
    { name: cookie.name, value: cookie.value, url: cookie.url, httpOnly: true, secure: cookie.secure, sameSite: "Lax" },
  ]);
}

/** The login page offers GitHub, and the button starts a real OAuth authorize redirect. */
export async function expectGitHubOAuthHandshake(page: Page): Promise<void> {
  let authorizeUrl: string | null = null;
  await page.route("https://github.com/**", async (route) => {
    authorizeUrl = route.request().url();
    await route.abort();
  });
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Sign in to your care workspace" })).toBeVisible();
  await page.getByRole("button", { name: "Continue with GitHub" }).click();
  await expect.poll(() => authorizeUrl, { timeout: 15_000 }).not.toBeNull();
  const url = new URL(authorizeUrl ?? "");
  expect(url.pathname).toBe("/login/oauth/authorize");
  expect(url.searchParams.get("client_id")).toBeTruthy();
  expect(url.searchParams.get("redirect_uri")).toMatch(/\/api\/auth\/callback\/github$/);
  await page.unroute("https://github.com/**");
}
