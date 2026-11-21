import { api } from "@/lib/api";
import { rate, when } from "@/lib/format";

import { resolveFailed } from "../actions";

// Insights (phase 9): cost per stage and per booked interview, the recruiter agreement
// rate per stage, guardrail hit rates, the weekly re-grades, and jobs that failed every
// try (the dead letter) with Retry and Dismiss. Numbers only: no candidate text.

type Agreement = { decided: number; counted: number; agreed: number; overrides: number; rate: number | null };
type Insights = {
  costs: Record<string, number>;
  total_cost_usd: number;
  candidates: number;
  cost_per_candidate_usd: number | null;
  interviews_booked: number;
  cost_per_booked_interview_usd: number | null;
  agreement: Record<string, Agreement>;
  guardrails: Record<string, number>;
  safe_line_rate: number | null;
  regrades: { kind: string; ran_at: string; sample_size: number; scores: Record<string, number>; lowest: number | null }[];
};
type Failed = { id: string; kind: string; args: string[]; error: string; tries: number; first_seen: string };

const STAGE: Record<string, string> = {
  parse: "CV parsing",
  score: "CV scoring",
  match: "Job matching",
  rejection: "Rejection emails",
  screen_call: "Screening calls",
  screen_report: "Screen reports",
  booking_call: "Booking calls",
};
const GUARD: Record<string, string> = {
  cv_injection_flags: "CVs flagged for instructions aimed at the AI",
  rejection_fallbacks: "Rejection drafts that fell back to the template",
  call_safe_lines: "Call lines replaced by a fixed safe line",
  call_turns: "Call lines said by Sam",
  screen_injection_flags: "Calls flagged for instructions aimed at the AI",
};

function usd(n: number | null): string {
  return n === null ? "none yet" : `$${n < 0.01 ? n.toFixed(4) : n.toFixed(2)}`;
}

export default async function InsightsPage() {
  const [i, f] = await Promise.all([api.get<Insights>("/insights"), api.get<{ failed: Failed[] }>("/failed-jobs")]);
  return (
    <main className="h-page" style={{ padding: "24px 32px", display: "grid", gap: 24 }}>
      <header>
        <h1 className="h-h1">Insights</h1>
        <p className="h-note">What the agent costs and how often you agree with it. Numbers only.</p>
      </header>

      <section aria-labelledby="cost-h">
        <h2 id="cost-h" className="h-panel-title">Cost</h2>
        <p>
          <strong>{usd(i.total_cost_usd)}</strong> on models for {i.candidates} candidates (
          {usd(i.cost_per_candidate_usd)} each) · {i.interviews_booked} interviews booked (
          {usd(i.cost_per_booked_interview_usd)} per booked interview)
        </p>
        <table className="h-answers">
          <caption className="sr-only">Model cost per stage</caption>
          <thead>
            <tr>
              <th scope="col">Stage</th>
              <th scope="col">Cost</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(i.costs).map(([k, v]) => (
              <tr key={k}>
                <td>{STAGE[k] ?? k}</td>
                <td>{usd(v)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section aria-labelledby="agree-h">
        <h2 id="agree-h" className="h-panel-title">Agreement with the AI</h2>
        <p className="h-note">Decisions on an advance or reject recommendation that went the same way.</p>
        <ul>
          {Object.entries(i.agreement).map(([stage, a]) => (
            <li key={stage}>
              {stage === "screen" ? "After the screening call" : "After the CV score"}: {rate(a.rate)} ({a.agreed} of{" "}
              {a.counted}; {a.overrides} overrides)
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="guard-h">
        <h2 id="guard-h" className="h-panel-title">Guardrails</h2>
        <ul>
          {Object.entries(i.guardrails).map(([k, v]) => (
            <li key={k}>
              {GUARD[k] ?? k}: {v}
            </li>
          ))}
          <li>Safe line rate on calls: {i.safe_line_rate === null ? "no calls yet" : `${(i.safe_line_rate * 100).toFixed(1)}%`}</li>
        </ul>
      </section>

      <section aria-labelledby="regrade-h">
        <h2 id="regrade-h" className="h-panel-title">Weekly re-grades</h2>
        {i.regrades.length ? (
          <ul>
            {i.regrades.map((r) => (
              <li key={r.ran_at + r.kind}>
                {when(r.ran_at)} · {r.kind === "rejection" ? "rejection emails" : "screening calls"} ({r.sample_size}):{" "}
                {Object.entries(r.scores)
                  .map(([d, v]) => `${d.replaceAll("_", " ")} ${v.toFixed(2)}`)
                  .join(", ")}
                {r.lowest !== null ? ` · lowest ${r.lowest}` : ""}
              </li>
            ))}
          </ul>
        ) : (
          <p className="h-note">None yet. The weekly re-grade is off unless ONLINE_EVALS_ENABLED is set (it spends a little on the model); run make regrade by hand.</p>
        )}
      </section>

      <section aria-labelledby="failed-h">
        <h2 id="failed-h" className="h-panel-title">Jobs that failed every try</h2>
        {f.failed.length ? (
          <table className="h-answers">
            <caption className="sr-only">Failed jobs</caption>
            <thead>
              <tr>
                <th scope="col">Job</th>
                <th scope="col">Error</th>
                <th scope="col">First seen</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {f.failed.map((x) => (
                <tr key={x.id}>
                  <td>{x.kind.replaceAll("_", " ")}</td>
                  <td>{x.error}</td>
                  <td>{when(x.first_seen)}</td>
                  <td>
                    <form action={resolveFailed} style={{ display: "flex", gap: 6 }}>
                      <input type="hidden" name="failure_id" value={x.id} />
                      <button className="h-btn primary" name="action" value="retry">
                        Retry
                      </button>
                      <button className="h-btn" name="action" value="dismiss">
                        Dismiss
                      </button>
                    </form>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="h-note">None. Every queued job finished.</p>
        )}
      </section>
    </main>
  );
}
