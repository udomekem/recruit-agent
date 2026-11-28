import Link from "next/link";

import { api } from "@/lib/api";

import { jobAction } from "../../../actions";
import { DraftWait } from "./draft-wait";
import { RubricEditor } from "./rubric-editor";

// Job setup: the AI's draft rubric, edited and approved by the recruiter (approval opens the
// job); then the apply link, close and reopen. The API owns every rule (weights, ids, the
// protected attribute guard); this page only shows and sends.

type Rubric = {
  version: number;
  source: string;
  criteria: {
    id: string;
    kind: "must_have" | "nice_to_have";
    category: string;
    text: string;
    weight: number;
    years: number | null;
    evidence: string;
  }[];
  flags: { quote: string; concern: string; suggestion: string }[];
  model: string | null;
  approved_at: string | null;
};
type JobDetail = {
  id: string;
  state: string;
  state_version: number;
  title: string;
  location: string;
  work_arrangement: string;
  salary_min: number;
  salary_max: number;
  approved_rubric_version: number | null;
  rubrics: Rubric[];
  audit: { to_state: string; reason: string }[];
};

const STATE: Record<string, string> = {
  DRAFT: "The AI is drafting the rubric",
  RUBRIC_READY: "Rubric ready for your review",
  OPEN: "Open for applications",
  CLOSED: "Closed",
  NEEDS_REVIEW: "Needs your attention",
};

export default async function JobSetupPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const job = await api.get<JobDetail>(`/jobs/${id}`);
  const latest = [...job.rubrics].sort((a, b) => b.version - a.version)[0] ?? null;
  const applyBase = process.env.APPLY_BASE_URL ?? "http://localhost:8000";
  const lastReason = job.audit.length ? job.audit[job.audit.length - 1].reason : "";
  const editable = ["RUBRIC_READY", "NEEDS_REVIEW", "CLOSED"].includes(job.state);

  return (
    <>
      <div className="h-hero">
        <div>
          <div className="h-eyebrow">
            <Link href="/jobs" style={{ color: "inherit" }}>
              Job board
            </Link>{" "}
            · Set up
          </div>
          <h1 className="h-h1">{job.title}</h1>
          <p className="h-intro">
            {job.location} · {job.work_arrangement} · ${job.salary_min.toLocaleString("en-AU")} to $
            {job.salary_max.toLocaleString("en-AU")}
          </p>
          <p role="status">
            <span className={`h-pill${job.state === "OPEN" ? " ok" : " warn"}`}>{STATE[job.state] ?? job.state}</span>
          </p>
        </div>
      </div>

      {job.state === "DRAFT" ? (
        <div className="h-card">
          <div className="h-chead">
            <h2>Drafting the rubric</h2>
          </div>
          <p style={{ padding: "12px 20px" }}>
            The AI is reading the ad and writing the requirements. This takes about half a minute; the page
            refreshes by itself.
          </p>
          <DraftWait />
        </div>
      ) : null}

      {job.state === "NEEDS_REVIEW" ? (
        <div className="h-card">
          <div className="h-chead">
            <h2>The draft did not work</h2>
          </div>
          <p style={{ padding: "12px 20px 0" }}>{lastReason}</p>
          <form action={jobAction} style={{ padding: "12px 20px 20px" }} className="h-actions">
            <input type="hidden" name="job_id" value={job.id} />
            <input type="hidden" name="state_version" value={job.state_version} />
            <button className="h-btn primary" name="action" value="retry">
              Ask the AI to draft it again
            </button>
          </form>
        </div>
      ) : null}

      {!latest && job.state === "NEEDS_REVIEW" ? (
        <div className="h-card">
          <div className="h-chead">
            <div>
              <h2>Or write the rubric yourself</h2>
              <small>Add the requirements every CV should be scored against, then approve.</small>
            </div>
          </div>
          <RubricEditor
            jobId={job.id}
            stateVersion={job.state_version}
            version={0}
            criteria={[
              {
                id: "requirement_1",
                kind: "must_have",
                category: "skill",
                text: "",
                weight: 5,
                years: null,
                evidence: "",
              },
            ]}
            flags={[]}
            editable
            approved={false}
          />
        </div>
      ) : null}

      {latest && job.state !== "DRAFT" ? (
        <div className="h-card">
          <div className="h-chead">
            <div>
              <h2>Rubric (version {latest.version})</h2>
              <small>
                {latest.source === "ai" ? `Drafted by the AI (${latest.model ?? "model"})` : "Edited by a recruiter"}
                {latest.approved_at ? " · approved" : " · not approved yet"}
              </small>
            </div>
          </div>
          <RubricEditor
            jobId={job.id}
            stateVersion={job.state_version}
            version={latest.version}
            criteria={latest.criteria}
            flags={latest.flags}
            editable={editable}
            approved={Boolean(latest.approved_at)}
          />
        </div>
      ) : null}

      {job.state === "OPEN" || job.state === "CLOSED" ? (
        <div className="h-card">
          <div className="h-chead">
            <h2>{job.state === "OPEN" ? "Taking applications" : "Not taking applications"}</h2>
          </div>
          <div style={{ padding: "12px 20px 20px", display: "grid", gap: 10 }}>
            {job.state === "OPEN" ? (
              <p>
                Apply page for candidates:{" "}
                <a href={`${applyBase}/apply/${job.id}`} target="_blank" rel="noreferrer" style={{ color: "var(--h-blue)" }}>
                  {applyBase}/apply/{job.id}
                </a>
              </p>
            ) : null}
            <form action={jobAction} className="h-actions">
              <input type="hidden" name="job_id" value={job.id} />
              <input type="hidden" name="state_version" value={job.state_version} />
              <Link href={`/jobs/${job.id}`} className="h-btn">
                See candidates
              </Link>
              {job.state === "OPEN" ? (
                <button className="h-btn" name="action" value="close">
                  Close the job
                </button>
              ) : (
                <button className="h-btn primary" name="action" value="reopen">
                  Reopen the job
                </button>
              )}
            </form>
          </div>
        </div>
      ) : null}
    </>
  );
}
