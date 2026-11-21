import { expect, test } from "@playwright/test";

import { filterTodo, openCandidate, openJob, signIn } from "./helpers";

// Phase 6 brief: shortlist sends one invite; the link opens the call page with the AI and
// recording notice first; a typed chat with Sam works; the transcript shows on the
// candidate page. Without a model key (CI) Sam answers with its fixed safe lines; the full
// call to SCREEN_CALL_DONE is covered by the backend tests with a scripted model.

const MAILPIT = process.env.MAILPIT_URL ?? "http://localhost:8025";

type MailpitList = {
  messages: { ID: string; MessageID: string; Subject: string; Created: string; To: { Address: string }[] }[];
};

test("shortlist, invite, typed call with Sam, transcript on the candidate page", async ({ page, request }) => {
  test.setTimeout(150_000);
  const since = Date.now() - 5_000;
  await signIn(page);
  await openJob(page, "Data Analyst");
  await filterTodo(page, "advance");
  await openCandidate(page, page.locator("[data-row-link]").first());
  const candidateUrl = page.url();
  await page.keyboard.press("s");
  await page.keyboard.press("Enter");
  await page.waitForURL((u) => u.toString() !== candidateUrl);

  // Other specs shortlist too (tests run in parallel), so find this candidate's invite by
  // the address shown after shortlist (that view is logged, as for a recruiter).
  await page.goto(candidateUrl);
  const contact = (await page.locator(".h-contact p").first().textContent()) ?? "";
  const email = contact.match(/[\w.+-]+@[\w.-]+/)?.[0];
  expect(email, "no contact email after shortlist").toBeTruthy();

  // One invite arrives in the test inbox; its link is the only way to the call.
  let invite: MailpitList["messages"][number] | undefined;
  for (let i = 0; i < 40 && !invite; i++) {
    const list = (await (await request.get(`${MAILPIT}/api/v1/messages?limit=200`)).json()) as MailpitList;
    invite = list.messages.find(
      (m) =>
        m.MessageID.includes("screen-invite.") &&
        new Date(m.Created).getTime() >= since &&
        m.To.some((t) => t.Address === email),
    );
    if (!invite) await page.waitForTimeout(1000);
  }
  expect(invite, "no screening call invite arrived").toBeTruthy();
  const msg = (await (await request.get(`${MAILPIT}/api/v1/message/${invite!.ID}`)).json()) as { Text: string };
  expect(msg.Text).toContain("Sam will tell you it is an AI");
  const link = msg.Text.match(/https?:\/\/\S+\/call\/[0-9a-f]+\.[0-9a-f]+/)?.[0];
  expect(link, "no call link in the invite").toBeTruthy();

  await page.goto(link!);
  await expect(page.getByText("Sam is an AI assistant, not a person.")).toBeVisible();
  await expect(page.getByText(/This call is recorded and transcribed/)).toBeVisible();
  await page.getByRole("button", { name: "Type with Sam" }).click();
  await expect(page.locator("#log")).toContainText("this is Sam, an AI assistant");
  await page.getByLabel("Your answer").fill("Yes, that's fine, go ahead.");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.locator("#log .msg")).toHaveCount(3, { timeout: 30_000 });
  await page.screenshot({ path: "test-results/call-page.png", fullPage: true });

  // A tampered link is refused.
  const bad = await request.get(link!.slice(0, -1) + (link!.endsWith("0") ? "1" : "0"));
  expect(bad.status()).toBe(404);

  // The recruiter sees the attempt and the transcript.
  await page.goto(candidateUrl);
  await page.getByRole("tab", { name: "Screening call" }).click();
  await expect(page.getByRole("heading", { name: /Attempt 1 of 3/ })).toBeVisible();
  await page.getByText(/^Transcript/).click();
  await expect(page.getByLabel("Transcript")).toContainText("Yes, that's fine, go ahead.");
});
