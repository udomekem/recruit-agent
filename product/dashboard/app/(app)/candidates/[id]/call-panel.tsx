"use client";

import { useState, useTransition } from "react";

import type { BookingOut, CallCapture, ScreenCall, ScreenReport } from "@/lib/api";
import { BAND_LABEL, when } from "@/lib/format";

import { practiceCall } from "../../actions";

const STATUS: Record<string, string> = {
  invited: "Invite sent, waiting for the candidate",
  in_progress: "In progress",
  completed: "Completed",
  declined: "Ended: did not agree to the recording",
  handoff: "Ended: asked for a person",
  ended_abuse: "Ended: abusive language",
  later: "Asked to do it later",
  voicemail: "Voicemail",
  dropped: "Dropped before the end",
  expired: "Link expired",
  failed: "Failed (the assistant could not answer)",
};

const FLAG: Record<string, string> = {
  wants_human: "Asked for a person",
  call_later: "Asked to do it later",
  voicemail: "Voicemail",
  hostile: "Hostile language",
  injection_suspected: "Tried to give the assistant instructions",
  protected_detail: "Shared a personal detail (not used)",
  changed_answer: "Changed an answer",
  time_limit: "Hit the time limit",
};

const QUESTION: Record<string, string> = {
  right_to_work: "Right to work in Australia",
  expected_salary: "Expected salary",
  notice_period: "Notice period",
  location_fit: "Location and work arrangement",
  current_role: "Current or most recent role",
};

function show(v: unknown): string {
  if (v === null || v === undefined) return "not given";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return v >= 1000 ? `$${v.toLocaleString("en-AU")}` : String(v);
  if (typeof v === "object" && v && "text" in v) return String((v as { text: string }).text);
  if (typeof v === "object" && v && "min" in v && "max" in v) {
    const r = v as { min: number; max: number };
    return `$${r.min.toLocaleString("en-AU")} to $${r.max.toLocaleString("en-AU")}`;
  }
  return String(v);
}

function Confirms({ captures }: { captures: Record<string, CallCapture> }) {
  const keys = Object.keys(QUESTION).filter((k) => k in captures);
  const jobs = Object.entries(captures).filter(([, v]) => "answered" in v);
  return (
    <>
      <table className="h-answers">
        <caption className="sr-only">Application answers confirmed on the call</caption>
        <thead>
          <tr>
            <th scope="col">Question</th>
            <th scope="col">Application</th>
            <th scope="col">On the call</th>
          </tr>
        </thead>
        <tbody>
          {keys.map((k) => {
            const c = captures[k];
            return (
              <tr key={k}>
                <td>{QUESTION[k]}</td>
                <td>{show(c.application_value)}</td>
                <td>
                  {c.unclear && c.value === null ? "unclear" : show(c.value)}
                  {c.changed ? <strong className="h-flag serious" style={{ marginLeft: 6 }}>Changed</strong> : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {jobs.length ? (
        <p className="h-note">
          Experience questions: {jobs.map(([k, v]) => `${k.replaceAll("_", " ")} ${v.answered ? "answered" : "not answered"}`).join(", ")}.
          The answers are in the transcript; scoring them comes in the next phase.
        </p>
      ) : null}
    </>
  );
}

const RED_FLAG: Record<string, string> = {
  inconsistent_with_cv: "Answers contradict each other",
  evasive: "Avoided the question",
  unprofessional: "Unprofessional",
};

/** Phase 7: the screen report. The model scored the answers with quotes; code made the
 * call score, total and band. Quotes are the candidate's own words (checked). */
function Report({ r }: { r: ScreenReport }) {
  return (
    <section aria-labelledby="report-h" className="h-contact" style={{ marginBottom: 12 }}>
      <h3 id="report-h" className="h-section" style={{ marginTop: 0 }}>
        Screen report · AI recommendation: {BAND_LABEL[r.band] ?? r.band}
      </h3>
      <p className="h-meta">
        Call {r.call_score === null ? "not scored" : r.call_score.toFixed(0)} · CV {r.cv_score.toFixed(1)} · screen
        total {r.total.toFixed(1)} (60% CV, 40% call)
      </p>
      {r.summary ? <p>{r.summary}</p> : null}
      <ul style={{ paddingLeft: 18, margin: "6px 0" }}>
        {r.reasons.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
      {r.questions.filter((q) => q.asked).map((q) => (
        <div key={q.criterion_id} className="h-req">
          <span className="h-verdict" data-v={q.declined ? "not_met" : (q.points ?? 0) >= 60 ? "met" : (q.points ?? 0) >= 40 ? "partly_met" : "not_met"}>
            {q.declined ? "Declined" : `${(q.points ?? 0).toFixed(0)}`}
          </span>
          <div>
            <span className="h-rq">{q.criterion_id.replaceAll("_", " ")}</span>
            {!q.declined ? (
              <span className="h-rk">
                relevance {q.relevance} · depth {q.depth} · evidence {q.evidence} (of 5)
              </span>
            ) : null}
            {q.reason ? <p className="h-why">{q.reason}</p> : null}
            {(q.quotes ?? []).map((quote) => (
              <p key={quote} className="h-quote" style={{ cursor: "default" }}>
                &ldquo;{quote}&rdquo;
              </p>
            ))}
          </div>
        </div>
      ))}
      {r.flags.length || r.red_flags.length ? (
        <p aria-label="Report flags" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {r.flags.map((f) => (
            <span key={f.kind + f.text} className="h-flag serious">
              {f.text}
            </span>
          ))}
          {r.red_flags.map((f) => (
            <span key={f.kind + f.quote} className="h-flag serious" title={f.quote}>
              {RED_FLAG[f.kind] ?? f.kind}
            </span>
          ))}
        </p>
      ) : null}
      {r.communication ? <p className="h-note">Communication (not scored): {r.communication}</p> : null}
      <p className="h-meta">
        prompt transcript-scorer {r.prompt_version ?? "none"} · model {r.model ?? "none"}
        {r.cost_usd ? ` · $${r.cost_usd.toFixed(4)}` : ""}
      </p>
    </section>
  );
}

function Practice({ jobId }: { jobId: string | null }) {
  const [pending, start] = useTransition();
  const [result, setResult] = useState<{ url?: string; error?: string } | null>(null);
  if (!jobId) return null;
  return (
    <div style={{ marginTop: 16 }}>
      <button
        type="button"
        className="h-btn"
        disabled={pending}
        onClick={() => start(async () => setResult(await practiceCall(jobId)))}
      >
        {pending ? "Creating…" : "Try a practice call for this job"}
      </button>
      {result?.url ? (
        <p className="h-note">
          Practice link (24 hours, nothing is saved to a candidate):{" "}
          <a href={result.url} target="_blank" rel="noreferrer" style={{ color: "var(--h-blue)" }}>
            open the call page
          </a>
        </p>
      ) : null}
      {result?.error ? <p role="alert" className="h-note">{result.error}</p> : null}
    </div>
  );
}

/** Phase 6: the screening call tab. Transcript text is candidate speech: text nodes only. */
export function CallPanel({
  calls,
  jobId,
  booking,
}: {
  calls: ScreenCall[];
  jobId: string | null;
  booking?: BookingOut | null;
}) {
  const latest = [...calls].reverse();
  return (
    <section aria-labelledby="call-h">
      <h2 id="call-h" className="h-panel-title">
        Screening call
      </h2>
      {booking ? (
        <p role="status" className="h-contact" style={{ marginBottom: 12 }}>
          <strong>Interview booked:</strong> {booking.said} ·{" "}
          {booking.status === "invited" ? "calendar invite sent" : booking.status}
        </p>
      ) : null}
      <p className="h-note">
        Sam, the AI assistant, says it is an AI and asks before recording. It confirms the
        application answers and asks about experience; it makes no decision.
      </p>
      {latest.length === 0 ? <p className="h-note">Sam sends a call invite when the candidate is shortlisted.</p> : null}
      {latest.map((c) => (
        <article key={c.id} className="h-event" aria-label={`Call attempt ${c.attempt}`}>
          <h3 className="h-section">
            {c.purpose === "booking" ? "Booking call" : `Attempt ${c.attempt} of 3`} ·{" "}
            {STATUS[c.status] ?? c.status}
          </h3>
          <p className="h-meta">
            {c.channel === "phone" ? "Phone" : c.channel === "web" ? "Voice in the browser" : "Typed chat"}
            {c.started_at ? ` · started ${when(c.started_at)}` : ` · link valid until ${when(c.expires_at)}`}
            {c.ended_at ? ` · ended ${when(c.ended_at)}` : ""}
            {c.consent_at ? ` · recording agreed ${when(c.consent_at)}` : ""}
          </p>
          {c.report ? <Report r={c.report} /> : null}
          {c.end_reason ? <p>{c.end_reason}</p> : null}
          {c.flags.length ? (
            <p aria-label="Call flags" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {[...new Set(c.flags.map((f) => f.kind))].map((k) => (
                <span key={k} className={`h-flag${k === "changed_answer" || k === "hostile" ? " serious" : ""}`}>
                  {FLAG[k] ?? k}
                </span>
              ))}
            </p>
          ) : null}
          {c.preferred_time ? <p className="h-note">Preferred time: {c.preferred_time}</p> : null}
          {Object.keys(c.captures).length ? <Confirms captures={c.captures} /> : null}
          {c.candidate_questions.length ? (
            <>
              <h4 className="h-section">Questions for the team</h4>
              <ul>
                {c.candidate_questions.map((q, i) => (
                  <li key={i}>{q}</li>
                ))}
              </ul>
            </>
          ) : null}
          {c.turns.length ? (
            <details>
              <summary>Transcript ({c.turns.length} turns)</summary>
              <ol className="h-transcript" aria-label="Transcript">
                {c.turns.map((t) => (
                  <li key={t.position} data-speaker={t.speaker}>
                    <strong>{t.speaker === "sam" ? "Sam (AI)" : "Candidate"}:</strong> {t.text}
                  </li>
                ))}
              </ol>
            </details>
          ) : null}
          {c.erased ? <p className="h-note">The transcript was erased with the candidate&apos;s data.</p> : null}
          {c.model_calls ? (
            <p className="h-meta">
              prompt screen-caller {c.prompt_version} · model {c.model} · {c.model_calls} model calls · $
              {c.cost_usd.toFixed(4)}
              {c.latency_p95_ms !== null ? ` · p95 reply ${(c.latency_p95_ms / 1000).toFixed(1)} s` : ""}
            </p>
          ) : null}
        </article>
      ))}
      <Practice jobId={jobId} />
    </section>
  );
}
