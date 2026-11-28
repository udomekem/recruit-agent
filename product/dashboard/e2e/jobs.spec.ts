import { expect, test } from "@playwright/test";

import { ALERT, signIn } from "./helpers";

// Creating a job in the dashboard: the form, then the rubric step. With a model key the AI
// drafts the rubric and the recruiter approves it; without one (CI) the draft fails and the
// recruiter writes the rubric by hand. Either way approving opens the job with an apply link.

const AD =
  "Northwind Talent is hiring a Payroll Officer for its Sydney office. You will run fortnightly payroll " +
  "for 400 staff, reconcile payroll accounts and answer staff questions. Essential: at least 2 years of " +
  "end to end payroll experience in Australia, and working knowledge of the Fair Work awards. " +
  "Desirable: experience with Xero Payroll. Hybrid, three days a week in the office.";

test("create a job, review the rubric, approve it and the job opens", async ({ page }) => {
  test.setTimeout(150_000);
  await signIn(page);
  await page.goto("/jobs");
  await page.getByRole("link", { name: "+ New job" }).click();
  await expect(page.getByRole("heading", { name: "Create a job." })).toBeVisible();

  // a short ad is refused with a message
  const title = `Payroll Officer ${Date.now()}`;
  await page.getByLabel("Job title").fill(title);
  await page.getByLabel("Job ad (the full text)").fill("Too short.");
  await page.getByLabel("Location").fill("Sydney NSW");
  await page.getByLabel("Salary from (AUD a year)").fill("75000");
  await page.getByLabel("Salary to (AUD a year)").fill("90000");
  await page.getByLabel("Job ad (the full text)").evaluate((el) => el.removeAttribute("minlength"));
  await page.getByRole("button", { name: "Create job and draft the rubric" }).click();
  await expect(page.locator(ALERT)).toContainText("at least 200 characters");
  // what was typed is kept, so the recruiter only fixes the ad
  await expect(page.getByLabel("Job title")).toHaveValue(title);
  await expect(page.getByLabel("Salary to (AUD a year)")).toHaveValue("90000");

  await page.getByLabel("Job ad (the full text)").fill(AD);
  await page.getByRole("button", { name: "Create job and draft the rubric" }).click();
  await page.waitForURL(/\/jobs\/[0-9a-f-]+\/setup$/);
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();

  // wait for the AI's draft, or for the failed draft (no model key)
  const drafted = page.getByRole("heading", { name: /^Rubric \(version \d+\)$/ });
  const byHand = page.getByRole("heading", { name: "Or write the rubric yourself" });
  await expect(drafted.or(byHand)).toBeVisible({ timeout: 90_000 });

  if (await byHand.isVisible()) {
    await page.getByLabel("Requirement 1", { exact: true }).fill("At least 2 years of end to end payroll experience in Australia");
  } else {
    // a protected wording edit is refused by the API and shown
    const first = page.getByLabel("Requirement 1", { exact: true });
    const original = await first.inputValue();
    await first.fill("Young payroll officer under 30");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.locator(ALERT)).toContainText("Requirement 1: protected");
    await first.fill(original);
    await expect(page.locator(ALERT)).toHaveCount(0);
  }
  await page.screenshot({ path: "test-results/job-rubric.png", fullPage: true });
  await page.getByRole("button", { name: "Approve and open the job" }).click();
  await expect(page.getByText("Open for applications")).toBeVisible({ timeout: 20_000 });
  const apply = page.getByRole("link", { name: /\/apply\/[0-9a-f-]+$/ });
  await expect(apply).toBeVisible();

  // the job board lists it as approved
  await page.goto("/jobs");
  await expect(page.getByRole("link", { name: title, exact: true })).toBeVisible();
});
