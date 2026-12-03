// Local-only: captures the README screenshots in docs/images/ from the seeded demo
// (make seed-demo). Synthetic data only. Not part of the test suites.
// Env: E2E_WEB_URL, E2E_AUTH_SECRET, E2E_GITHUB_ID, SHOTS_DIR, DEMO_IDS (JSON: ruth, james).
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const base = process.env.E2E_WEB_URL ?? "http://localhost:3000";
const out = process.env.SHOTS_DIR ?? "../docs/images";
const ids = JSON.parse(process.env.DEMO_IDS ?? "{}");
const mint = fileURLToPath(new URL("./support/mint-session.mjs", import.meta.url));
const cookie = JSON.parse(execFileSync(process.execPath, [mint], { encoding: "utf8" }));
const session = { name: cookie.name, value: cookie.value, url: cookie.url, httpOnly: true, sameSite: "Lax" };

const browser = await chromium.launch();
const desktop = await browser.newContext({ viewport: { width: 1440, height: 900 }, baseURL: base, deviceScaleFactor: 1 });
const page = await desktop.newPage();

async function shot(name, { full = false, clip } = {}) {
  await page.waitForTimeout(700);
  await page.evaluate(() => document.querySelectorAll("[data-sonner-toast]").forEach((t) => t.remove()));
  await page.screenshot({ path: `${out}/${name}.png`, fullPage: full, clip });
  process.stdout.write(`saved ${name}\n`);
}

await page.goto("/login", { waitUntil: "networkidle" });
await shot("login");

await desktop.addCookies([session]);
await page.goto("/dashboard", { waitUntil: "networkidle" });
await page.getByText("Ruth Alvarez").first().waitFor();
await shot("dashboard");

const ruth = `/subjects/${ids.ruth}`;
await page.goto(ruth, { waitUntil: "networkidle" });
await shot("subject-overview");

await page.getByLabel("Ask about Ruth Alvarez").fill("Help me draft an update for my brothers about this week.");
await page.getByRole("button", { name: "Start", exact: true }).click();
await page.waitForURL(/\/turns\//);
const dialog = page.getByRole("dialog");
await dialog.getByRole("heading", { name: "Approve before it is sent" }).waitFor({ timeout: 90_000 });
await shot("hitl-review");
await dialog.getByRole("button", { name: "Approve and send" }).click();
await page.getByText("Every statement links to its source.").waitFor({ timeout: 90_000 });
await shot("live-turn", { full: true });

await page.goto(`${ruth}/reflections`, { waitUntil: "networkidle" });
await shot("reflections", { full: true });

await page.goto(`${ruth}/audit`, { waitUntil: "networkidle" });
await shot("audit-trail");

const james = `/subjects/${ids.james}`;
await page.goto(james, { waitUntil: "networkidle" });
await page.getByRole("textbox", { name: "Discharge note" }).fill(
  [
    "Discharge summary (synthetic), Kisumu County Referral Hospital",
    "Amlodipine 5 mg every morning",
    "Furosemide 40 mg every morning",
    "Follow up at the clinic in 7 days.",
    "Danger signs: difficulty breathing, swelling of the legs.",
  ].join("\n"),
);
await shot("app-b-discharge-note");
await page.getByRole("button", { name: "Add note" }).click();
await page.waitForURL(/\/turns\//);
await page.getByRole("region", { name: "CHW briefing" }).waitFor({ timeout: 90_000 });
await shot("app-b-teach-back-briefing", { full: true });

const phone = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, baseURL: base, deviceScaleFactor: 2 });
await phone.addCookies([session]);
const m = await phone.newPage();
for (const [name, path] of [["mobile-dashboard", "/dashboard"], ["mobile-subject", james]]) {
  await m.goto(path, { waitUntil: "networkidle" });
  await m.waitForTimeout(700);
  await m.screenshot({ path: `${out}/${name}.png` });
  process.stdout.write(`saved ${name}\n`);
}

await browser.close();
