"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api, ApiError, type Ranked } from "@/lib/api";
import { requireSession, signOut } from "@/lib/session";

export async function logout(): Promise<void> {
  await signOut();
  redirect("/login");
}

export type ActionResult = { error?: string; conflict?: boolean };

function message(e: unknown): ActionResult {
  if (e instanceof ApiError) {
    if (e.status === 409) {
      return {
        conflict: true,
        error: "This candidate changed since you opened it. Reload to see the latest.",
      };
    }
    return { error: e.detail };
  }
  throw e;
}

/** The next candidate to decide after `current`, in rank order (wrapping round). */
async function nextUndecided(jobId: string, current: string): Promise<string | null> {
  const ranked = await api.get<Ranked>(`/jobs/${jobId}/candidates`);
  const rows = ranked.scored;
  const at = rows.findIndex((r) => r.id === current);
  const ordered = [...rows.slice(at + 1), ...rows.slice(0, Math.max(at, 0))];
  return ordered.find((r) => r.state === "SCORED" && !r.erased)?.id ?? null;
}

export async function decide(input: {
  candidateId: string;
  jobId: string;
  choice: "shortlist" | "reject" | "advance";
  reason: string;
  expectedVersion: number;
}): Promise<ActionResult> {
  await requireSession();
  try {
    await api.post(`/candidates/${input.candidateId}/${input.choice}`, {
      reason: input.reason,
      expected_version: input.expectedVersion,
    });
  } catch (e) {
    return message(e);
  }
  revalidatePath(`/jobs/${input.jobId}`);
  const next = await nextUndecided(input.jobId, input.candidateId);
  redirect(next ? `/candidates/${next}` : `/jobs/${input.jobId}?done=1`);
}

export async function resolve(form: FormData): Promise<void> {
  await requireSession();
  const id = String(form.get("candidate_id"));
  const action = String(form.get("action")) === "retry" ? "resolve-retry" : "reject";
  const reason = String(form.get("reason") ?? "").trim() || "Resolved from the review queue";
  try {
    await api.post(`/candidates/${id}/${action}`, {
      reason,
      expected_version: Number(form.get("expected_version")),
    });
  } catch (e) {
    const r = message(e);
    redirect(`/review?error=${encodeURIComponent(r.error ?? "failed")}`);
  }
  revalidatePath("/review");
  redirect("/review?done=1");
}

export async function rescore(form: FormData): Promise<void> {
  await requireSession();
  const jobId = String(form.get("job_id"));
  const res = await api.post<{ queued: number }>(`/jobs/${jobId}/rescore`);
  redirect(`/jobs/${jobId}?rescoring=${res.queued}`);
}

// ---- rejection emails (phase 5) --------------------------------------------------------

export async function saveDraft(input: {
  candidateId: string;
  body: string;
  expectedDraftVersion: number;
}): Promise<ActionResult> {
  await requireSession();
  try {
    await api.put(`/candidates/${input.candidateId}/rejection`, {
      body: input.body,
      expected_draft_version: input.expectedDraftVersion,
    });
  } catch (e) {
    if (e instanceof ApiError && e.status === 422) {
      return { error: `Not saved. ${e.detail}` };
    }
    return message(e);
  }
  revalidatePath(`/candidates/${input.candidateId}`);
  return {};
}

export async function sendRejection(input: {
  candidateId: string;
  expectedVersion: number;
}): Promise<ActionResult> {
  await requireSession();
  try {
    await api.post(`/candidates/${input.candidateId}/send-rejection`, {
      reason: "rejection email sent",
      expected_version: input.expectedVersion,
    });
  } catch (e) {
    return message(e);
  }
  revalidatePath(`/candidates/${input.candidateId}`);
  revalidatePath("/review");
  return {};
}

export async function retryDelivery(form: FormData): Promise<void> {
  await requireSession();
  const id = String(form.get("candidate_id"));
  const back = String(form.get("back") ?? `/candidates/${id}`);
  try {
    await api.post(`/candidates/${id}/rejection/retry-delivery`);
  } catch (e) {
    const r = message(e);
    redirect(`/review?error=${encodeURIComponent(r.error ?? "failed")}`);
  }
  revalidatePath("/review");
  redirect(/^\/[a-z]/.test(back) ? back : "/review"); // same site paths only
}

// ---- connected inbox (phase 5B) ------------------------------------------------------------

const UUID = /^[0-9a-f-]{36}$/;

function idOf(form: FormData, key: string): string {
  const v = String(form.get(key) ?? "");
  if (!UUID.test(v)) redirect(`/inbox?error=${encodeURIComponent("unknown item")}`);
  return v;
}

async function inboxCall(fn: () => Promise<unknown>, done: string): Promise<void> {
  await requireSession();
  try {
    await fn();
  } catch (e) {
    const r = message(e);
    redirect(`/inbox?error=${encodeURIComponent(r.error ?? "failed")}`);
  }
  revalidatePath("/inbox");
  redirect(`/inbox?done=${encodeURIComponent(done)}`);
}

export async function connectMailpit(form: FormData): Promise<void> {
  const label = String(form.get("label") ?? "Applications").trim() || "Applications";
  await inboxCall(() => api.post("/inbox/mailpit", { label }), "The test inbox is connected.");
}

export async function startGmail(): Promise<void> {
  await requireSession();
  let url = "";
  try {
    url = (await api.post<{ url: string }>("/inbox/gmail/start")).url;
  } catch (e) {
    const r = message(e);
    redirect(`/inbox?error=${encodeURIComponent(r.error ?? "failed")}`);
  }
  // Only ever Google's own sign in page (the API builds the address).
  if (!url.startsWith("https://accounts.google.com/")) redirect("/inbox?error=unexpected%20sign%20in%20address");
  redirect(url);
}

export async function setLabel(form: FormData): Promise<void> {
  const id = idOf(form, "mailbox_id");
  const label = String(form.get("label") ?? "").trim();
  await inboxCall(() => api.put(`/inbox/mailboxes/${id}`, { label }), `Reading the label "${label}".`);
}

export async function setMailboxStatus(form: FormData): Promise<void> {
  const id = idOf(form, "mailbox_id");
  const status = String(form.get("status")) === "paused" ? "paused" : "active";
  await inboxCall(
    () => api.put(`/inbox/mailboxes/${id}`, { status }),
    status === "paused" ? "Paused." : "Reading again.",
  );
}

export async function pollNow(form: FormData): Promise<void> {
  const id = idOf(form, "mailbox_id");
  await inboxCall(() => api.post(`/inbox/mailboxes/${id}/poll`), "Checking now. Refresh in a moment.");
}

export async function disconnectMailbox(form: FormData): Promise<void> {
  const id = idOf(form, "mailbox_id");
  await inboxCall(() => api.post(`/inbox/mailboxes/${id}/disconnect`), "Disconnected. The access was deleted.");
}

export async function pickJob(form: FormData): Promise<void> {
  const id = idOf(form, "candidate_id");
  const jobId = idOf(form, "job_id");
  await inboxCall(
    () => api.post(`/candidates/${id}/pick-job`, { job_id: jobId, expected_version: Number(form.get("expected_version")) }),
    "Job set. The CV is being scored.",
  );
}

/** Phase 6: a practice screening call for a job (no candidate; nothing moves). */
export async function practiceCall(jobId: string): Promise<{ url?: string; error?: string }> {
  await requireSession();
  if (!/^[0-9a-f-]{36}$/.test(jobId)) return { error: "Unknown job." };
  try {
    const r = await api.post<{ url: string }>(`/jobs/${jobId}/test-call`);
    return { url: r.url };
  } catch (e) {
    if (e instanceof ApiError) return { error: e.detail };
    throw e;
  }
}

/** Phase 9: retry or dismiss a job that failed every try. */
export async function resolveFailed(form: FormData): Promise<void> {
  await requireSession();
  const id = String(form.get("failure_id") ?? "");
  const action = String(form.get("action")) === "retry" ? "retry" : "dismiss";
  if (!/^[0-9a-f-]{36}$/.test(id)) return;
  try {
    await api.post(`/failed-jobs/${id}/${action}`);
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
  }
  revalidatePath("/insights");
}

// ---- Jobs: create, rubric review and approval ---------------------------------------------

export type FormState = { error?: string };
/** The New job form keeps what was typed when the job is refused (React resets a form after its action). */
export type JobFormState = FormState & { values?: Record<string, string> };

/** Create a job from the New job form; the AI drafts its rubric next. */
export async function createJob(_prev: JobFormState, form: FormData): Promise<JobFormState> {
  await requireSession();
  const num = (k: string) => Number(String(form.get(k) ?? "").replace(/[^\d]/g, ""));
  const body = {
    title: String(form.get("title") ?? "").trim(),
    description: String(form.get("description") ?? "").trim(),
    location: String(form.get("location") ?? "").trim(),
    work_arrangement: String(form.get("work_arrangement") ?? "onsite"),
    salary_min: num("salary_min"),
    salary_max: num("salary_max"),
  };
  const values = Object.fromEntries(
    ["title", "description", "location", "work_arrangement", "salary_min", "salary_max"].map((k) => [k, String(form.get(k) ?? "")]),
  );
  if (body.description.length < 200) {
    return { error: "Paste the full job ad: at least 200 characters, so the AI can find the requirements.", values };
  }
  if (body.salary_max < body.salary_min) return { error: "The top of the salary range is below the bottom.", values };
  let id: string;
  try {
    id = (await api.post<{ id: string }>("/jobs", body)).id;
  } catch (e) {
    if (e instanceof ApiError) return { error: e.detail, values };
    throw e;
  }
  revalidatePath("/jobs");
  redirect(`/jobs/${id}/setup`);
}

export type CriterionIn = {
  id: string;
  kind: "must_have" | "nice_to_have";
  category: string;
  text: string;
  weight: number;
  years: number | null;
  evidence: string;
};

/** Save the recruiter's edited rubric (a new version), then optionally approve and open. */
export async function saveRubric(input: {
  jobId: string;
  criteria: CriterionIn[];
  flags: unknown[];
  stateVersion: number;
  approve: boolean;
}): Promise<FormState> {
  await requireSession();
  try {
    await api.post(`/jobs/${input.jobId}/rubric`, {
      criteria: input.criteria,
      flags: input.flags,
      reason: "Rubric edited in the dashboard",
      expected_version: input.stateVersion,
    });
    if (input.approve) {
      const job = await api.get<{ rubrics: { version: number }[] }>(`/jobs/${input.jobId}`);
      const latest = Math.max(...job.rubrics.map((r) => r.version));
      await api.post(`/jobs/${input.jobId}/approve`, { version: latest, reason: "Approved in the dashboard" });
    }
  } catch (e) {
    if (e instanceof ApiError) return { error: e.detail };
    throw e;
  }
  revalidatePath(`/jobs/${input.jobId}/setup`);
  revalidatePath("/jobs");
  return {};
}

/** Approve the AI's draft as it is, and open the job. */
export async function approveRubric(input: { jobId: string; version: number }): Promise<FormState> {
  await requireSession();
  try {
    await api.post(`/jobs/${input.jobId}/approve`, { version: input.version, reason: "Approved in the dashboard" });
  } catch (e) {
    if (e instanceof ApiError) return { error: e.detail };
    throw e;
  }
  revalidatePath(`/jobs/${input.jobId}/setup`);
  revalidatePath("/jobs");
  return {};
}

/** Close, reopen, or ask the AI to draft the rubric again. */
export async function jobAction(form: FormData): Promise<void> {
  await requireSession();
  const id = String(form.get("job_id") ?? "");
  const action = String(form.get("action") ?? "");
  const path = { close: "close", reopen: "reopen", retry: "retry-build" }[action];
  if (!/^[0-9a-f-]{36}$/.test(id) || !path) return;
  try {
    await api.post(`/jobs/${id}/${path}`, {
      reason: { close: "Closed in the dashboard", reopen: "Reopened in the dashboard", retry: "Draft the rubric again" }[action],
      expected_version: Number(form.get("state_version")),
    });
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
  }
  revalidatePath(`/jobs/${id}/setup`);
  revalidatePath("/jobs");
}
