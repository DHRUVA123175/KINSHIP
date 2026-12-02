// Local-only: records a captioned walkthrough of the seeded demo to a video file.
// Synthetic data only (make seed-demo). Not part of the test suites.
// Env: E2E_WEB_URL, E2E_AUTH_SECRET, E2E_GITHUB_ID, VIDEO_DIR, DEMO_IDS (JSON of subject/turn ids).
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const base = process.env.E2E_WEB_URL ?? "http://localhost:3000";
const out = process.env.VIDEO_DIR ?? "../var/video";
const ids = JSON.parse(process.env.DEMO_IDS ?? "{}");
const mint = fileURLToPath(new URL("./support/mint-session.mjs", import.meta.url));
const size = { width: 1440, height: 900 };

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: size,
  baseURL: base,
  recordVideo: { dir: out, size },
  reducedMotion: "no-preference",
});
const page = await context.newPage();
const wait = (ms) => page.waitForTimeout(ms);

async function caption(title, body = "") {
  await page.evaluate(
    ([t, b]) => {
      let el = document.getElementById("__demo_caption");
      if (!el) {
        el = document.createElement("div");
        el.id = "__demo_caption";
        el.style.cssText =
          "position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:2147483647;" +
          "max-width:980px;padding:14px 22px;border-radius:14px;background:rgba(10,32,30,.92);" +
          "color:#fff;font:500 19px/1.4 system-ui,-apple-system,sans-serif;" +
          "box-shadow:0 10px 30px rgba(0,0,0,.25);pointer-events:none;text-align:center";
        document.body.appendChild(el);
      }
      el.innerHTML =
        `<div style="font-weight:700;font-size:21px">${t}</div>` +
        (b ? `<div style="opacity:.85;font-size:17px;margin-top:4px">${b}</div>` : "");
    },
    [title, body],
  );
}

async function card(title, lines, ms) {
  await page.setContent(`<html><body style="margin:0;height:100vh;display:flex;align-items:center;
    justify-content:center;background:linear-gradient(135deg,#0b3b36,#0f5c53);color:#fff;
    font-family:system-ui,-apple-system,sans-serif;text-align:center">
    <div><div style="font-size:64px;font-weight:800;letter-spacing:.5px">${title}</div>
    ${lines.map((l) => `<div style="font-size:26px;opacity:.9;margin-top:14px">${l}</div>`).join("")}
    </div></body></html>`);
  await wait(ms);
}

async function go(path) {
  await page.goto(path, { waitUntil: "networkidle" });
  await wait(600);
}

async function scroll(total, steps = 10, pause = 140) {
  for (let i = 0; i < steps; i++) {
    await page.mouse.wheel(0, total / steps);
    await wait(pause);
  }
}

async function scrollTo(locator) {
  await locator.first().scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollBy({ top: -120, behavior: "instant" }));
  await wait(500);
}

const subject = (key) => `/subjects/${ids[key]}`;
const turn = (key, t) => `${subject(key)}/turns/${ids[t]}`;

// 1. Title
await card("KINSHIP", ["One care-coordination skeleton. Two products.", "All people and data shown are synthetic."], 4000);

// 2. Login
await go("/login");
await caption("Sign in", "Every answer links to its source. Messages to others wait for approval.");
await wait(3500);

const cookie = JSON.parse(execFileSync(process.execPath, [mint], { encoding: "utf8" }));
await context.addCookies([{ name: cookie.name, value: cookie.value, url: cookie.url, httpOnly: true, sameSite: "Lax" }]);

// 3. Dashboard
await go("/dashboard");
await page.getByRole("heading", { name: "Today" }).waitFor();
await page.getByText("Ruth Alvarez").first().waitFor({ timeout: 30_000 });
await wait(800);
await caption("App A and App B on one dashboard", "Three family-care people and three post-discharge patients.");
await wait(4500);

// 4. Ruth: subject page
await go(subject("ruth"));
await caption("App A: Ruth Alvarez, dementia, 9 medicines", "Her daughter Sarah manages her care remotely.");
await wait(3000);
await scroll(500, 8);
await wait(1500);
await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
await wait(800);

// 5. Live turn with HITL
await caption("Sarah asks one question", "KINSHIP plans which specialists to run.");
const ask = page.getByLabel("Ask about Ruth Alvarez");
await ask.click();
await ask.pressSequentially("Help me draft an update for my brothers about this week.", { delay: 35 });
await wait(600);
await page.getByRole("button", { name: "Start", exact: true }).click();
await page.waitForURL(/\/turns\//);
await caption("Live: plan, specialists, verifiers, citations", "Each specialist's output is checked by its own verifier.");
const dialog = page.getByRole("dialog");
await dialog.getByRole("heading", { name: "Approve before it is sent" }).waitFor({ timeout: 90_000 });
await wait(1200);
await caption("Nothing goes to her brothers until she approves", "Drafts to third parties always pause for a human.");
await wait(4000);
await dialog.getByRole("button", { name: "Approve and send" }).click();
await page.getByText("Every statement links to its source.").waitFor({ timeout: 90_000 });
await wait(800);
await caption("Approved, delivered, and recorded", "Every sentence carries a source tag that opens the audit view.");
await wait(3500);
await scroll(700, 10);
await wait(1800);

// 6. Reflections (drift)
await go(`${subject("ruth")}/reflections`);
await caption("Weekly reflections: drift detection", "Each week is compared with Ruth's own baseline from the month before.");
await wait(3500);
const signal = page.getByText("SIGNAL", { exact: false });
if (await signal.count()) await scrollTo(signal);
await caption("Evening confusion: SIGNAL, three weeks running", "Every number cites the caregiver's own log entries.");
await wait(4500);
await scroll(900, 12);
await wait(1500);

// 7. Audit trail
await go(`${subject("ruth")}/audit`);
await caption("Audit trail", "Append-only and hash-chained: inputs, plans, verifications, approvals.");
await wait(4000);

// 8. App B: James, live
await card("App B", ["Post-discharge navigator, Kisumu, Kenya", "Same skeleton. Different roster, knowledge base, and channels."], 3500);
await go(subject("james"));
await page.getByRole("heading", { level: 1, name: "James Otieno" }).waitFor();
await caption("James Otieno, home from hospital", "This view is for his community health worker. James uses SMS.");
await wait(3000);
const note = page.getByRole("textbox", { name: "Discharge note" });
await note.click();
await note.fill(
  [
    "Discharge summary (synthetic), Kisumu County Referral Hospital",
    "Amlodipine 5 mg every morning",
    "Furosemide 40 mg every morning",
    "Follow up at the clinic in 7 days.",
    "Danger signs: difficulty breathing, swelling of the legs.",
  ].join("\n"),
);
await caption("The health worker adds the discharge note", "Danger signs on a note are taught, not treated as an emergency.");
await wait(2500);
await page.getByRole("button", { name: "Add note" }).click();
await page.waitForURL(/\/turns\//);
await caption("Three specialists run in order", "Parse the note, teach the medicines, brief the health worker.");
const brief = page.getByRole("region", { name: "CHW briefing" });
await brief.waitFor({ timeout: 90_000 });
await wait(2500);
const teach = page.getByRole("region", { name: "Teach-back" });
await scrollTo(teach);
await caption("Teach-back in plain language", "James is asked to explain his medicines back in his own words.");
await wait(4500);
await scrollTo(brief);
await caption("Pre-visit briefing for the health worker", "Medicines, danger signs from the note, and teach-back status, each cited.");
await wait(4500);

// 10. Close
await card("KINSHIP", ["Built with Kiro: specs, steering, hooks, custom agents, property tests.", "Kiroween 2026, Skeleton Crew"], 4500);

const video = page.video();
await context.close();
await browser.close();
console.log(video ? await video.path() : "no video");
