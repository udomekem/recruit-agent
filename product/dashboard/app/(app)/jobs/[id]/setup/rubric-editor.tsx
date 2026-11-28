"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { approveRubric, type CriterionIn, saveRubric } from "../../../actions";

type Flag = { quote: string; concern: string; suggestion: string };

const WEIGHTS: Record<CriterionIn["kind"], number[]> = { must_have: [3, 4, 5], nice_to_have: [1, 2] };
const CATEGORIES = ["skill", "experience", "qualification", "licence", "other"];
const CONCERN: Record<string, string> = {
  age: "age",
  sex_or_gender: "sex or gender",
  race_or_nationality: "race or nationality",
  disability: "disability",
  family_or_carer: "family or carer status",
  religion: "religion",
  sexuality: "sexuality",
};

function slug(text: string, taken: Set<string>): string {
  const base =
    text
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .replace(/^[^a-z]+/, "")
      .slice(0, 40) || "requirement";
  let id = base.length >= 2 ? base : `req_${base}`;
  let n = 2;
  while (taken.has(id)) id = `${base}_${n++}`;
  return id;
}

/** Review the AI's rubric: edit the wording, must have or nice to have, weight, category,
 * years; add or remove requirements; then approve, which opens the job. */
export function RubricEditor(props: {
  jobId: string;
  stateVersion: number;
  version: number;
  criteria: CriterionIn[];
  flags: Flag[];
  editable: boolean;
  approved: boolean;
}) {
  const router = useRouter();
  const [rows, setRows] = useState<CriterionIn[]>(props.criteria);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [pending, start] = useTransition();
  const changed = JSON.stringify(rows) !== JSON.stringify(props.criteria);

  function update(i: number, patch: Partial<CriterionIn>) {
    setError(null);
    setNote(null);
    setRows((r) =>
      r.map((c, n) => {
        if (n !== i) return c;
        const next = { ...c, ...patch };
        if (patch.kind && !WEIGHTS[patch.kind].includes(next.weight)) next.weight = WEIGHTS[patch.kind][0];
        return next;
      }),
    );
  }

  function add() {
    const text = "New requirement";
    setRows((r) => [
      ...r,
      {
        id: slug(text, new Set(r.map((c) => c.id))),
        kind: "nice_to_have",
        category: "skill",
        text,
        weight: 1,
        years: null,
        evidence: text,
      },
    ]);
  }

  function submit(approve: boolean) {
    setError(null);
    setNote(null);
    start(async () => {
      const r =
        !changed && approve && props.version > 0
          ? await approveRubric({ jobId: props.jobId, version: props.version })
          : await saveRubric({
              jobId: props.jobId,
              // a new requirement's evidence is its own wording (the recruiter wrote it)
              criteria: rows.map((c) => ({ ...c, evidence: c.evidence || c.text })),
              flags: props.flags,
              stateVersion: props.stateVersion,
              approve,
            });
      if (r.error) {
        // the API names a requirement by its id; show its row number instead
        const n = rows.findIndex((c) => r.error!.startsWith(`${c.id}:`));
        setError(n >= 0 ? `Requirement ${n + 1}:${r.error.slice(rows[n].id.length + 1)}` : r.error);
      }
      else {
        setNote(approve ? "Approved. The job is open for applications." : "Saved as a new version.");
        router.refresh();
      }
    });
  }

  return (
    <div style={{ padding: "8px 20px 20px" }}>
      {props.flags.length ? (
        <div role="note" className="h-contact" style={{ margin: "8px 0 14px" }}>
          <strong>Wording in the ad to check</strong>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
            {props.flags.map((f, i) => (
              <li key={i}>
                &ldquo;{f.quote}&rdquo; may suggest {CONCERN[f.concern] ?? f.concern.replaceAll("_", " ")}.{" "}
                {f.suggestion}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <table className="h-table" aria-label="Rubric requirements">
        <thead>
          <tr>
            <th scope="col">Requirement</th>
            <th scope="col">Type</th>
            <th scope="col">Weight</th>
            <th scope="col" className="hide-sm">
              Category
            </th>
            <th scope="col" className="hide-sm">
              Years
            </th>
            {props.editable ? <th scope="col">
              <span className="sr-only">Remove</span>
            </th> : null}
          </tr>
        </thead>
        <tbody>
          {rows.map((c, i) => (
            <tr key={c.id}>
              <td style={{ minWidth: 260 }}>
                {props.editable ? (
                  <input
                    aria-label={`Requirement ${i + 1}`}
                    className="h-input"
                    value={c.text}
                    maxLength={300}
                    onChange={(e) => update(i, { text: e.target.value })}
                  />
                ) : (
                  c.text
                )}
              </td>
              <td>
                {props.editable ? (
                  <select
                    aria-label={`Type of requirement ${i + 1}`}
                    className="h-select"
                    value={c.kind}
                    onChange={(e) => update(i, { kind: e.target.value as CriterionIn["kind"] })}
                  >
                    <option value="must_have">Must have</option>
                    <option value="nice_to_have">Nice to have</option>
                  </select>
                ) : c.kind === "must_have" ? (
                  "Must have"
                ) : (
                  "Nice to have"
                )}
              </td>
              <td>
                {props.editable ? (
                  <select
                    aria-label={`Weight of requirement ${i + 1}`}
                    className="h-select"
                    value={c.weight}
                    onChange={(e) => update(i, { weight: Number(e.target.value) })}
                  >
                    {WEIGHTS[c.kind].map((w) => (
                      <option key={w} value={w}>
                        {w}
                      </option>
                    ))}
                  </select>
                ) : (
                  c.weight
                )}
              </td>
              <td className="hide-sm">
                {props.editable ? (
                  <select
                    aria-label={`Category of requirement ${i + 1}`}
                    className="h-select"
                    value={c.category}
                    onChange={(e) => update(i, { category: e.target.value })}
                  >
                    {CATEGORIES.map((k) => (
                      <option key={k} value={k}>
                        {k}
                      </option>
                    ))}
                  </select>
                ) : (
                  c.category
                )}
              </td>
              <td className="hide-sm">
                {props.editable ? (
                  <input
                    aria-label={`Years for requirement ${i + 1}`}
                    className="h-input"
                    style={{ width: 70 }}
                    inputMode="numeric"
                    value={c.years ?? ""}
                    onChange={(e) => {
                      const v = e.target.value.replace(/[^\d]/g, "");
                      update(i, { years: v ? Math.min(Number(v), 40) : null });
                    }}
                  />
                ) : (
                  (c.years ?? "")
                )}
              </td>
              {props.editable ? (
                <td>
                  <button
                    type="button"
                    className="h-btn small"
                    aria-label={`Remove requirement ${i + 1}`}
                    onClick={() => setRows((r) => r.filter((_, n) => n !== i))}
                  >
                    Remove
                  </button>
                </td>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="h-note">
        Must haves weigh 3 to 5, nice to haves 1 to 2. At least one must have. Wording about age, gender, family,
        health, religion or origin is refused.
      </p>

      {error ? (
        <p role="alert" className="h-error">
          {error}
        </p>
      ) : null}
      {note ? <p role="status">{note}</p> : null}

      {props.editable ? (
        <div className="h-actions" style={{ marginTop: 14 }}>
          <button type="button" className="h-btn" onClick={add} disabled={pending}>
            Add a requirement
          </button>
          <button type="button" className="h-btn" onClick={() => submit(false)} disabled={pending || !changed}>
            Save changes
          </button>
          <button type="button" className="h-btn primary" onClick={() => submit(true)} disabled={pending}>
            {pending ? "Saving…" : "Approve and open the job"}
          </button>
        </div>
      ) : null}
    </div>
  );
}
