/**
 * App A full flow against a deployed environment: login, create a person, start a turn, watch
 * the live viewer, resolve the HITL review, then see a weekly reflection.
 */
import { expect, test } from "@playwright/test";

import { expectGitHubOAuthHandshake, signIn } from "./support/session";

test("caregiver: login, add a person, approve a family draft, see a reflection", async ({ page, context }) => {
  await expectGitHubOAuthHandshake(page);
  await signIn(context);
  const name = `E2E Rosa ${Date.now().toString(36)}`;

  await page.goto("/subjects/new");
  await page.getByLabel("What do you call them?").fill(name);
  await page.getByLabel("Your relationship").fill("Mother");
  await page.getByRole("button", { name: "Add person" }).click();
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
  const subjectUrl = page.url();

  await page.getByLabel(`Ask about ${name}`).fill("Help me draft an update for my brother.");
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await page.waitForURL(/\/turns\//);

  // The family draft needs the caregiver's approval before anything is sent; the live viewer
  // opens the review dialog as soon as the turn pauses.
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Approve before it is sent" })).toBeVisible();
  await dialog.getByRole("button", { name: "Approve and send" }).click();
  await expect(page.getByText("Every statement links to its source.")).toBeVisible();

  // Live viewer after resuming: pipeline, the specialist card, and its verifier result.
  await expect(page.getByRole("navigation", { name: "Turn progress" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Family comms", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Family comms verifier" })).toBeVisible();
  await expect(page.getByText(/Reviewed: Approve/)).toBeVisible();

  // Weekly reflection (fired through the admin route the scheduler uses).
  const subjectId = new URL(subjectUrl).pathname.split("/").at(-1) ?? "";
  const status = await page.evaluate(async (id) => {
    const response = await fetch("/api/proxy/v1/admin/scheduler/run/weekly-reflection", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ subject_id: id }),
    });
    return response.status;
  }, subjectId);
  expect(status).toBe(202);
  await expect
    .poll(
      async () => {
        await page.goto(`${subjectUrl}/reflections`);
        return page.locator("[aria-labelledby^='reflection-']").count();
      },
      { timeout: 60_000, intervals: [2_000] },
    )
    .toBeGreaterThan(0);
});
