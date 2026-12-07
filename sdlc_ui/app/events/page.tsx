"use client";

import { useEffect, useMemo, useState } from "react";

import {
  BoltIcon,
  GitBranchIcon,
  HashIcon,
  InfoIcon,
  UsersIcon,
} from "@/components/Icons";
import { SelectMenu } from "@/components/SelectMenu";
import { formatTeamLabel, useWorkspace } from "@/components/WorkspaceContext";
import { api } from "@/lib/client";

type Subscription = {
  id: string;
  agent?: string;
  workflow?: string;
  description?: string;
  event: { provider?: string; type?: string; action?: string };
  subject: "pull_request" | "metadata";
  repositories: string[];
};
type Options = { enabled: boolean; teams: { team: string; subscriptions: Subscription[] }[] };
type Sent = { matched?: number; duplicate?: boolean; delivery_id?: string };

// Simulated events for the event agents until the webhooks are set up (FR-TRIG-006, DEC-0016).
export default function EventsPage() {
  const [options, setOptions] = useState<Options | null>(null);
  const [team, setTeam] = useState("");
  const [subId, setSubId] = useState("");
  const [repository, setRepository] = useState("");
  const [number, setNumber] = useState("");
  const [subject, setSubject] = useState("");
  const [state, setState] = useState<"idle" | "sending">("idle");
  const [result, setResult] = useState("");
  const [loadFailed, setLoadFailed] = useState(false);
  const { notifyError, dismissNotificationByKey } = useWorkspace();

  useEffect(() => {
    api<Options>("/api/events").then(
      (o) => {
        setOptions(o);
        setLoadFailed(false);
        dismissNotificationByKey("events-load");
        if (o.teams.length) setTeam(o.teams[0].team);
      },
      (e: unknown) => {
        setLoadFailed(true);
        notifyError(e, { title: "Unable to load events", dedupeKey: "events-load", durationMs: 0 });
      },
    );
    return () => dismissNotificationByKey("events-load");
  }, [dismissNotificationByKey, notifyError]);

  const subs = useMemo(() => options?.teams.find((t) => t.team === team)?.subscriptions ?? [], [options, team]);
  const sub = subs.find((s) => s.id === subId) ?? subs[0];
  useEffect(() => {
    setSubId(subs[0]?.id ?? "");
  }, [subs]);
  useEffect(() => {
    setRepository(sub?.repositories[0] ?? "");
  }, [sub]);

  const teamOptions = useMemo(
    () =>
      (options?.teams ?? []).map((t) => ({
        value: t.team,
        label: formatTeamLabel(t.team),
        description: `${t.subscriptions.length} subscription${t.subscriptions.length === 1 ? "" : "s"} available`,
      })),
    [options],
  );

  const subOptions = useMemo(
    () =>
      subs.map((s) => ({
        value: s.id,
        label: s.id,
        badge: s.workflow,
        description: s.agent ? `${s.agent} · ${s.event.provider ?? "event"} ${s.event.type ?? ""}`.trim() : s.description,
      })),
    [subs],
  );

  const repoOptions = useMemo(
    () =>
      (sub?.repositories ?? []).map((r) => ({
        value: r,
        label: r,
      })),
    [sub],
  );

  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sub) return;
    setState("sending");
    setResult("");
    const form: Record<string, unknown> = { team, subscription: sub.id, repository };
    if (sub.subject === "pull_request") form.number = Number(number);
    else form.subject = subject;
    try {
      const sent = await api<Sent>("/api/events", { method: "POST", body: JSON.stringify(form) });
      setResult(
        sent.duplicate
          ? `Already sent (${sent.delivery_id}): no second run was started.`
          : `Sent as ${sent.delivery_id}: ${sent.matched} run${sent.matched === 1 ? "" : "s"} queued for ${sub.agent}.`,
      );
    } catch (err) {
      notifyError(err, { title: "Unable to send event" });
    } finally {
      setState("idle");
    }
  };

  if (options === null) {
    return (
      <main className="content-page">
        <div className="page-intro">
          <h1>Put your agents to work.</h1>
          <p className="page-subtitle">Trigger the same workflows as a webhook, without waiting for an event.</p>
        </div>
        <p className="muted-copy">{loadFailed ? "Unable to load simulated events." : "Loading…"}</p>
      </main>
    );
  }

  if (!options.enabled) {
    return (
      <main className="content-page">
        <div className="page-intro">
          <h1>Put your agents to work.</h1>
          <p className="page-subtitle">Simulated events are off here, or none of your teams may send them.</p>
        </div>
      </main>
    );
  }

  return (
    <main className="content-page">
      <div className="page-intro">
        <h1>Put your agents to work.</h1>
        <p className="page-subtitle">
          Trigger the same workflows as a webhook, without waiting for an event.
        </p>
      </div>

      <div className="two-col-layout events-layout">
        <section className="panel-card form-card">
          <div className="form-card-head">
            <h2>Send an event</h2>
            <span className="tinted-badge">Manual trigger</span>
          </div>

          <form className="figma-form" onSubmit={send}>
            <div className="field-group">
              <label htmlFor="ev-team">Team</label>
              <SelectMenu
                id="ev-team"
                value={team}
                options={teamOptions}
                onChange={setTeam}
                icon={<UsersIcon size={16} />}
                placeholder="Choose a team"
              />
              <small className="field-hint">Choose the team that will run this workflow.</small>
            </div>

            <div className="field-group">
              <label htmlFor="ev-sub">Subscription</label>
              <SelectMenu
                id="ev-sub"
                value={sub?.id ?? ""}
                options={subOptions}
                onChange={setSubId}
                icon={<BoltIcon size={16} />}
                placeholder="Pick a subscription"
              />
              {sub && (
                <small className="field-hint">
                  {sub.agent ? `${sub.agent}` : "Workflow"} · {sub.workflow ?? sub.event.type}
                  {sub.description ? ` — ${sub.description}` : ""}
                </small>
              )}
            </div>

            {sub && sub.repositories.length > 0 && (
              <div className="field-group">
                <label htmlFor="ev-repo">Repository</label>
                <SelectMenu
                  id="ev-repo"
                  value={repository}
                  options={repoOptions}
                  onChange={setRepository}
                  icon={<GitBranchIcon size={16} />}
                  placeholder="Choose a repository"
                />
                <small className="field-hint">The repository this event applies to.</small>
              </div>
            )}

            {sub?.subject === "pull_request" ? (
              <div className="field-group">
                <label htmlFor="ev-pr">Pull request number</label>
                <div className="input-with-icon">
                  <HashIcon size={15} className="field-icon" />
                  <input
                    id="ev-pr"
                    type="number"
                    min={1}
                    required
                    placeholder="Enter pull request number"
                    value={number}
                    onChange={(e) => setNumber(e.target.value)}
                  />
                </div>
                <small className="field-hint">Required for workflows that operate on a pull request.</small>
              </div>
            ) : (
              <div className="field-group">
                <label htmlFor="ev-subject">Subject</label>
                <input
                  id="ev-subject"
                  type="text"
                  required
                  placeholder="Enter event subject"
                  value={subject}
                  onChange={(e) => setSubject(e.target.value)}
                />
              </div>
            )}

            {result && (
              <p className="inline-banner success" role="status">
                {result}
              </p>
            )}

            <div className="form-divider" />

            <button
              type="submit"
              className="btn-primary btn-full btn-tall"
              disabled={state === "sending" || !sub}
            >
              <BoltIcon size={16} />
              <span>{state === "sending" ? "Sending…" : "Send event"}</span>
            </button>
          </form>
        </section>

        <aside className="guide-stack">
          <div className="guide-card">
            <div className="guide-emblem">
              <BoltIcon size={22} />
            </div>
            <h3>From event to action</h3>

            <ol className="step-list">
              <li>
                <span className="step-num">1</span>
                <div>
                  <strong>Choose your team</strong>
                  <p>Use the right team context and configuration.</p>
                </div>
              </li>
              <li>
                <span className="step-num">2</span>
                <div>
                  <strong>Pick a subscription</strong>
                  <p>Select the workflow and agent that should respond.</p>
                </div>
              </li>
              <li>
                <span className="step-num">3</span>
                <div>
                  <strong>Set the target</strong>
                  <p>Add the repository and pull request for this run.</p>
                </div>
              </li>
            </ol>
          </div>

          <div className="callout-card">
            <span className="callout-icon">
              <InfoIcon size={16} />
            </span>
            <div>
              <strong>Before you send</strong>
              <p>
                Agents may create pull requests or run other actions. Double-check your target before starting.
              </p>
            </div>
          </div>
        </aside>
      </div>
    </main>
  );
}
