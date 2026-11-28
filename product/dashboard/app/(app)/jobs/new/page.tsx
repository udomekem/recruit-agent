import Link from "next/link";

import { NewJobForm } from "./new-job-form";

// New job: the recruiter pastes the ad; the AI drafts a rubric from it, which the
// recruiter reviews and approves before the job opens for applications.
export default function NewJobPage() {
  return (
    <>
      <div className="h-hero">
        <div>
          <div className="h-eyebrow">
            <Link href="/jobs" style={{ color: "inherit" }}>
              Job board
            </Link>{" "}
            · New job
          </div>
          <h1 className="h-h1">Create a job.</h1>
          <p className="h-intro">
            Paste the job ad. The AI reads it and drafts a rubric: the must haves and nice to haves every CV is
            scored against. You review and approve it before the job opens. The five standard screening questions
            (right to work, salary, notice period, location, current role) are added for you.
          </p>
        </div>
      </div>
      <div className="h-card">
        <div className="h-chead">
          <div>
            <h2>Job details</h2>
            <small>Step 1 of 2: then review the rubric</small>
          </div>
        </div>
        <NewJobForm />
      </div>
    </>
  );
}
