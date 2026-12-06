"use client";

// A workflow's questions in the chat (FR-HUM-001, FR-SDLC-004, DEC-0012): user_agent's workflows pause with
// `adk_request_input`; this renders each one and sends the user's answer back, which resumes the workflow.
// The answer is only ever text the user chose; what it means is decided by the workflow and user_agent_mcp.

import { useHumanInTheLoop } from "@copilotkit/react-core/v2";
import { useState } from "react";

import {
  applyLabel,
  describeAnswer,
  type Finding,
  groupFindings,
  initialChoice,
  reviewAnswer,
  reviewerLabel,
} from "@/lib/questions";
type Epic = { key: string; summary: string; url?: string };
type Payload = {
  kind?: string;
  summary?: string; // the question without typing hints (the message keeps them for text-only surfaces)
  document?: { kind?: string; title?: string; preview?: string };
  feature?: { summary?: string; estimate?: string };
  stories?: { summary: string; story_points?: number | null }[];
  epics?: Epic[];
  chosen_epic?: string;
  proposed_epic?: { summary: string; description?: string } | null;
  round?: number;
  findings?: Finding[];
  from?: string;
  to?: string;
  control_id?: string;
  pull_request?: { url?: string; number?: number };
};
type Args = { message?: string; payload?: Payload };
type Respond = ((answer: unknown) => Promise<void>) | undefined;

const safeLink = (url?: string) => (url && /^https:\/\//.test(url) ? url : undefined);

function Answered({ payload, result }: { payload: Payload; result?: string }) {
  return <p className="answered">{describeAnswer(payload.kind, result, payload.to)}</p>;
}

function FindingItem({ f, checked, toggle, disabled }: { f: Finding; checked: boolean; toggle: () => void; disabled: boolean }) {
  return (
    <li className={`finding severity-${f.severity}`}>
      <label>
        <input type="checkbox" checked={checked} onChange={toggle} disabled={disabled} aria-label={`Apply ${f.id}`} />
        <span className="finding-body">
          <span className="finding-head">
            <strong>{f.id}</strong>
            {f.location && f.location !== "-" && <span className="where">{f.location}</span>}
            <small className="tool-meta">{reviewerLabel(f)}</small>
          </span>
          <span className="problem">{f.problem}</span>
          {f.suggestion && f.suggestion !== "-" && (
            <span className="suggestion">
              <em>Suggested change:</em> {f.suggestion}
            </span>
          )}
        </span>
      </label>
    </li>
  );
}

function Findings({ payload, respond }: { payload: Payload; respond: Respond }) {
  const findings = payload.findings ?? [];
  const [chosen, setChosen] = useState<Set<string>>(() => initialChoice(findings));
  const [note, setNote] = useState("");
  const set = (ids: string[], on: boolean) =>
    setChosen((s) => {
      const next = new Set(s);
      for (const id of ids) {
        if (on) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  const count = findings.filter((f) => chosen.has(f.id)).length;
  return (
    <>
      {payload.document?.title && (
        <p className="question-doc">
          {payload.document.kind}: <strong>{payload.document.title}</strong>
          {payload.round ? <small className="tool-meta"> · round {payload.round}</small> : null}
        </p>
      )}
      {groupFindings(findings).map((g) => {
        const ids = g.findings.map((f) => f.id);
        const all = ids.every((id) => chosen.has(id));
        return (
          <details key={g.severity} className={`finding-group severity-${g.severity}`} open={g.open}>
            <summary>
              <span className="badge">{g.label}</span> {g.findings.length}
              <small className="tool-meta"> · {g.hint}</small>
            </summary>
            <button type="button" className="link-button" onClick={() => set(ids, !all)} disabled={!respond}>
              {all ? "Untick all" : "Tick all"}
            </button>
            <ul className="findings">
              {g.findings.map((f) => (
                <FindingItem key={f.id} f={f} checked={chosen.has(f.id)} toggle={() => set([f.id], !chosen.has(f.id))} disabled={!respond} />
              ))}
            </ul>
          </details>
        );
      })}
      <textarea
        placeholder="Anything else to change? Your own notes go to the reviser with the ticked findings (optional)"
        value={note}
        onChange={(e) => setNote(e.target.value)}
        disabled={!respond}
        rows={2}
      />
      <div className="actions">
        <button
          type="button"
          className="primary"
          onClick={() => respond?.(reviewAnswer(findings, chosen, note))}
          disabled={!respond || (!count && !note.trim())}
        >
          {applyLabel(count, note)}
        </button>
        <button type="button" onClick={() => respond?.("keep")} disabled={!respond}>
          Keep the document as it is
        </button>
      </div>
    </>
  );
}

function Preview({ payload }: { payload: Payload }) {
  const doc = payload.document;
  if (!doc?.preview) return null;
  return (
    <details className="question-preview">
      <summary>
        Show the {doc.kind ?? "document"}
        {doc.title ? `: ${doc.title}` : ""}
      </summary>
      <pre>{doc.preview}</pre>
    </details>
  );
}

const NEW_EPIC = "__new__";

// DEC-0013: the user approves the feature and its stories and chooses its epic: an open one, or the proposed one,
// created only on this approval.
function FeatureApproval({ payload, respond }: { payload: Payload; respond: Respond }) {
  const epics = payload.epics ?? [];
  const proposed = payload.proposed_epic;
  const initial = payload.chosen_epic || (epics.length ? "" : proposed ? NEW_EPIC : "");
  const [epic, setEpic] = useState(initial);
  const points = (payload.stories ?? []).reduce((sum, s) => sum + (s.story_points ?? 0), 0);
  const approve = () =>
    respond?.(epic === NEW_EPIC ? { approve: true, create_epic: true } : { approve: true, epic });
  return (
    <>
      <div className="feature-summary">
        <strong>{payload.feature?.summary}</strong>
        {payload.feature?.estimate && <span className="badge">size {payload.feature.estimate}</span>}
        <small className="tool-meta">
          {" "}
          {payload.stories?.length ?? 0} stories{points ? ` · ${points} points` : ""}
        </small>
      </div>
      <ol className="feature-stories">
        {(payload.stories ?? []).map((s, i) => (
          <li key={`${s.summary}-${i}`}>
            {s.summary}
            {s.story_points ? <small className="tool-meta"> · {s.story_points} pts</small> : null}
          </li>
        ))}
      </ol>
      <fieldset className="epic-choice" disabled={!respond}>
        <legend>Epic</legend>
        {epics.map((e) => (
          <label key={e.key}>
            <input type="radio" name="epic" checked={epic === e.key} onChange={() => setEpic(e.key)} />
            <span>
              <strong>{e.key}</strong> {e.summary}
            </span>
          </label>
        ))}
        {proposed && (
          <label>
            <input type="radio" name="epic" checked={epic === NEW_EPIC} onChange={() => setEpic(NEW_EPIC)} />
            <span>
              Create a new epic: <strong>{proposed.summary}</strong>
              {proposed.description && <small className="tool-meta"> · {proposed.description}</small>}
            </span>
          </label>
        )}
        {!epics.length && !proposed && <p className="tool-empty">No open epic found and none proposed.</p>}
      </fieldset>
      <div className="actions">
        <button type="button" className="primary" onClick={approve} disabled={!respond || !epic}>
          Approve and create in Jira
        </button>
        <button type="button" onClick={() => respond?.({ approve: false })} disabled={!respond}>
          Not yet
        </button>
      </div>
    </>
  );
}

function FreeText({ respond }: { respond: Respond }) {
  const [text, setText] = useState("");
  return (
    <div className="actions">
      <input value={text} onChange={(e) => setText(e.target.value)} disabled={!respond} placeholder="Your answer" />
      <button type="button" className="primary" onClick={() => text.trim() && respond?.(text.trim())} disabled={!respond}>
        Send
      </button>
    </div>
  );
}

function Question({ args, respond, result }: { args: Args; respond: Respond; result?: string }) {
  const payload = args.payload ?? {};
  const link = safeLink(payload.pull_request?.url);
  return (
    <div className="question" role="group" aria-label="The workflow asks">
      <p className="message">{payload.summary || args.message}</p>
      {result !== undefined ? (
        <Answered payload={payload} result={result} />
      ) : payload.kind === "feature_approval" ? (
        <FeatureApproval payload={payload} respond={respond} />
      ) : payload.kind === "review_findings" ? (
        <Findings payload={payload} respond={respond} />
      ) : payload.kind === "team_scope" ? (
        <div className="actions">
          <button type="button" className="primary" onClick={() => respond?.("yes")} disabled={!respond}>
            Switch to {payload.to}
          </button>
          <button type="button" onClick={() => respond?.("no")} disabled={!respond}>
            Stay in {payload.from}
          </button>
        </div>
      ) : payload.kind === "artifact_approval" ? (
        <>
        <Preview payload={payload} />
        <div className="actions">
          <button type="button" className="primary" onClick={() => respond?.("yes")} disabled={!respond}>
            Approve and commit
          </button>
          <button type="button" onClick={() => respond?.("no")} disabled={!respond}>
            Not yet
          </button>
        </div>
        </>
      ) : payload.kind === "record_confirmation" ? (
        <>
        <Preview payload={payload} />
        <div className="actions">
          <button type="button" className="primary" onClick={() => respond?.("yes")} disabled={!respond}>
            Confirm and open a pull request
          </button>
          <button type="button" onClick={() => respond?.("no")} disabled={!respond}>
            Not now
          </button>
        </div>
        </>
      ) : payload.kind === "merge_wait" ? (
        <div className="actions">
          {link && (
            <a href={link} target="_blank" rel="noreferrer noopener">
              Open the pull request
            </a>
          )}
          <button type="button" className="primary" onClick={() => respond?.("merged")} disabled={!respond}>
            It is merged, carry on
          </button>
          <button type="button" onClick={() => respond?.("cancel")} disabled={!respond}>
            Stop here
          </button>
        </div>
      ) : (
        <FreeText respond={respond} />
      )}
    </div>
  );
}

export function WorkflowQuestions() {
  useHumanInTheLoop<Args>({
    name: "adk_request_input",
    description: "A question from a running workflow; the user answers it here.",
    render: (props) => (
      <Question
        args={(props.args ?? {}) as Args}
        respond={props.respond as Respond}
        result={props.status === "complete" ? (props.result as string) : undefined}
      />
    ),
  });
  return null;
}
