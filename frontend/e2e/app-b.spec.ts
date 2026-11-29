/**
 * App B full flow against a deployed environment: login, add a recently discharged patient,
 * add the discharge note, then see the parsed plan, the teach-back lesson, and the CHW briefing.
 */
import { expect, test } from "@playwright/test";

import { expectGitHubOAuthHandshake, signIn } from "./support/session";

// Synthetic note; the medicine name and schedule are invented.
const NOTE = [
  "Discharge summary (synthetic)",
  "Synmedol 1 tablet every morning",
  "Follow up at the clinic in 7 days.",
  "Danger signs: difficulty breathing.",
].join("\n");

test("health worker: add a patient, add a discharge note, see teach-back and briefing", async ({ page, context }) => {
  await expectGitHubOAuthHandshake(page);
  await signIn(context);
  const name = `E2E Amina ${Date.now().toString(36)}`;

  await page.goto("/subjects/new");
  await page.getByText("Post-discharge navigator").click();
  await page.getByLabel("What do you call them?").fill(name);
  await page.getByRole("button", { name: "Add person" }).click();
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();

  await page.getByRole("textbox", { name: "Discharge note" }).fill(NOTE);
  await page.getByRole("button", { name: "Add note" }).click();
  await page.waitForURL(/\/turns\//);

  await expect(page.getByText("Every statement links to its source.")).toBeVisible();
  for (const worker of ["Discharge parser", "Health educator", "Chw briefing"]) {
    await expect(page.getByRole("heading", { name: worker, exact: true })).toBeVisible();
  }
  const teachBack = page.getByRole("region", { name: "Teach-back" });
  await expect(teachBack).toContainText("Synmedol");
  await expect(teachBack).toContainText("?");
  const briefing = page.getByRole("region", { name: "CHW briefing" });
  await expect(briefing).toContainText("New discharge note");
  await expect(briefing).toContainText("Teach-back");
  // The note lists a danger sign as an instruction; it must not be escalated as a report.
  await expect(page.getByText("Waiting for your review")).toHaveCount(0);
});
