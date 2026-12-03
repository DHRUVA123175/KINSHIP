// Local-only screenshot tour of the frontend. Synthetic data only. Not part of the test suites.
// Env: E2E_WEB_URL, E2E_AUTH_SECRET, E2E_GITHUB_ID (same as the E2E suites). Output: SHOTS_DIR.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const base = process.env.E2E_WEB_URL ?? "http://localhost:3000";
const out = process.env.SHOTS_DIR ?? "../var/shots";
const mint = fileURLToPath(new URL("./support/mint-session.mjs", import.meta.url));

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, baseURL: base });
const page = await context.newPage();
const shot = async (name) => {
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${out}/${name}.png`, fullPage: true });
  process.stdout.write(`saved ${name}\n`);
};

await page.goto("/");
await shot("01-home");
await page.goto("/login");
await shot("02-login");

const cookie = JSON.parse(execFileSync(process.execPath, [mint], { encoding: "utf8" }));
await context.addCookies([{ name: cookie.name, value: cookie.value, url: cookie.url, httpOnly: true, sameSite: "Lax" }]);

await page.goto("/subjects/new");
await shot("03-new-person");
await page.getByLabel("What do you call them?").fill("Rosa (synthetic)");
await page.getByLabel("Your relationship").fill("Mother");
await page.getByRole("button", { name: "Add person" }).click();
await page.getByRole("heading", { level: 1, name: "Rosa (synthetic)" }).waitFor();
const rosaUrl = page.url();
await shot("04-app-a-person");
await page.getByLabel("Ask about Rosa (synthetic)").fill("Help me draft an update for my brother.");
await page.getByRole("button", { name: "Start", exact: true }).click();
await page.waitForURL(/\/turns\//);
await page.getByRole("dialog").getByRole("heading", { name: "Approve before it is sent" }).waitFor({ timeout: 60_000 });
await shot("05-app-a-hitl-review");
await page.getByRole("dialog").getByRole("button", { name: "Approve and send" }).click();
await page.getByText("Every statement links to its source.").waitFor({ timeout: 60_000 });
await shot("06-app-a-turn-result");

const rosaId = new URL(rosaUrl).pathname.split("/").at(-1);
await page.evaluate(async (id) => {
  await fetch("/api/proxy/v1/admin/scheduler/run/weekly-reflection", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ subject_id: id }),
  });
}, rosaId);
for (let i = 0; i < 30; i++) {
  await page.goto(`${rosaUrl}/reflections`);
  if ((await page.locator("[aria-labelledby^='reflection-']").count()) > 0) break;
  await page.waitForTimeout(2000);
}
await shot("07-app-a-reflections");
await page.goto(`${rosaUrl}/audit`);
await shot("08-app-a-audit");

await page.goto("/subjects/new");
await page.getByText("Post-discharge navigator").click();
await page.getByLabel("What do you call them?").fill("Amina (synthetic)");
await page.getByRole("button", { name: "Add person" }).click();
await page.getByRole("heading", { level: 1, name: "Amina (synthetic)" }).waitFor();
await shot("09-app-b-patient");
await page.getByRole("textbox", { name: "Discharge note" }).fill(
  [
    "Discharge summary (synthetic)",
    "Synmedol 1 tablet every morning",
    "Follow up at the clinic in 7 days.",
    "Danger signs: difficulty breathing.",
  ].join("\n"),
);
await page.getByRole("button", { name: "Add note" }).click();
await page.waitForURL(/\/turns\//);
await page.getByRole("region", { name: "CHW briefing" }).waitFor({ timeout: 90_000 });
await shot("10-app-b-teachback-briefing");

await page.goto("/dashboard");
await shot("11-dashboard");
await page.goto("/settings");
await shot("12-settings");

const mobile = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, baseURL: base });
await mobile.addCookies([{ name: cookie.name, value: cookie.value, url: cookie.url, httpOnly: true, sameSite: "Lax" }]);
const m = await mobile.newPage();
await m.goto("/dashboard");
await m.waitForTimeout(800);
await m.screenshot({ path: `${out}/13-mobile-dashboard.png`, fullPage: true });
process.stdout.write("saved 13-mobile-dashboard\n");

await browser.close();
