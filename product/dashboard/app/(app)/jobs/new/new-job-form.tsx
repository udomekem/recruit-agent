"use client";

import { useActionState } from "react";

import { createJob, type JobFormState } from "../../actions";

export function NewJobForm() {
  const [state, action, pending] = useActionState<JobFormState, FormData>(createJob, {});
  // refill the fields after a refusal (React clears a form once its action runs)
  const v = state.values ?? {};
  return (
    <form action={action} style={{ padding: "8px 20px 20px", display: "grid", gap: 2, maxWidth: 760 }}>
      <label htmlFor="title" className="h-label">
        Job title
      </label>
      <input id="title" name="title" defaultValue={v.title} className="h-input" required maxLength={120} placeholder="Data Analyst" />

      <label htmlFor="description" className="h-label">
        Job ad (the full text)
      </label>
      <textarea
        id="description"
        name="description"
        defaultValue={v.description}
        className="h-input"
        required
        minLength={200}
        maxLength={20000}
        rows={12}
        placeholder="Paste the whole ad: the role, what they'll do, the essential and desirable requirements."
      />

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14 }}>
        <div>
          <label htmlFor="location" className="h-label">
            Location
          </label>
          <input id="location" name="location" defaultValue={v.location} className="h-input" required minLength={2} placeholder="Sydney NSW" />
        </div>
        <div>
          <label htmlFor="work_arrangement" className="h-label">
            Work arrangement
          </label>
          <select id="work_arrangement" name="work_arrangement" className="h-input" defaultValue={v.work_arrangement || "hybrid"}
            key={v.work_arrangement}>
            <option value="onsite">On site</option>
            <option value="hybrid">Hybrid</option>
            <option value="remote">Remote</option>
          </select>
        </div>
        <div>
          <label htmlFor="salary_min" className="h-label">
            Salary from (AUD a year)
          </label>
          <input id="salary_min" name="salary_min" defaultValue={v.salary_min} className="h-input" required inputMode="numeric" placeholder="90000" />
        </div>
        <div>
          <label htmlFor="salary_max" className="h-label">
            Salary to (AUD a year)
          </label>
          <input id="salary_max" name="salary_max" defaultValue={v.salary_max} className="h-input" required inputMode="numeric" placeholder="110000" />
        </div>
      </div>

      {state.error ? (
        <p role="alert" className="h-error" style={{ marginTop: 12 }}>
          {state.error}
        </p>
      ) : null}
      <div className="h-actions" style={{ marginTop: 18 }}>
        <button type="submit" className="h-btn primary" disabled={pending}>
          {pending ? "Creating…" : "Create job and draft the rubric"}
        </button>
      </div>
    </form>
  );
}
