"use client";

// Every tool call as a Figma-styled card (FR-AGT-005):
// - `whoami` renders the Figma Access overview capability card (Screen 03)
// - Running workflows render the Figma "In progress" activity card (Screen 04)
// - All other tools render sleek expandable cards with checkmarks, facts, items and previews.

import { useAgent, UseAgentUpdate, useRenderTool } from "@copilotkit/react-core/v2";
import Link from "next/link";

import {
  ArrowRightIcon,
  BookIcon,
  CheckIcon,
  ChevronDownIcon,
  DocumentIcon,
  InfoIcon,
  SpinnerIcon,
  UsersIcon,
} from "@/components/Icons";
import { type Card, parseResult, toolCard } from "@/lib/toolcards";

function StageText() {
  const { agent } = useAgent({ updates: [UseAgentUpdate.OnStateChanged] });
  const stage = (agent?.state as { progress?: unknown } | undefined)?.progress;
  return typeof stage === "string" && stage ? stage : "";
}

function AccessOverviewCard({ raw }: { raw: Record<string, unknown> }) {
  const access = (raw.access ?? {}) as { sources?: string[]; tool_groups?: string[] };
  const teams = Object.keys((raw.teams ?? {}) as Record<string, unknown>);
  const sources = Array.isArray(access.sources) ? access.sources : [];

  return (
    <details className="tool-card tool-access">
      <summary>
        <ToolMark status="done" />
        <span className="tool-label">Workspace access</span>
        <span className="tool-detail">
          Knowledge, Artifacts, Identity &amp; teams{teams.length ? ` · Teams: ${teams.join(", ")}` : ""}
        </span>
        <ChevronDownIcon size={14} className="tool-chevron" aria-hidden="true" />
      </summary>
      <div className="tool-body tool-body-unbounded">
        <div className="access-overview">
          <div className="access-list-card">
            <div className="access-row">
              <span className="access-row-icon">
                <BookIcon size={16} />
              </span>
              <div className="access-row-copy">
                <strong>Knowledge</strong>
                <span>
                  {sources.length
                    ? `Search, explore, and read cited sources (${sources.join(", ")})`
                    : "Search, explore, and read cited sources"}
                </span>
              </div>
              <span className="access-row-check">
                <CheckIcon size={15} />
              </span>
            </div>

            <div className="access-row">
              <span className="access-row-icon">
                <DocumentIcon size={16} />
              </span>
              <div className="access-row-copy">
                <strong>Artifacts</strong>
                <span>Find, create, and update saved work</span>
              </div>
              <span className="access-row-check">
                <CheckIcon size={15} />
              </span>
            </div>

            <div className="access-row">
              <span className="access-row-icon">
                <UsersIcon size={16} />
              </span>
              <div className="access-row-copy">
                <strong>Identity &amp; teams</strong>
                <span>
                  {teams.length
                    ? `Signed in as ${String(raw.email ?? "")} · Teams: ${teams.join(", ")}`
                    : "View your account and team membership"}
                </span>
              </div>
              <span className="access-row-check">
                <CheckIcon size={15} />
              </span>
            </div>
          </div>

          <div className="access-banner">
            <span className="access-banner-icon">
              <InfoIcon size={16} />
            </span>
            <div>
              <strong>External tools &amp; connections</strong>
              <p>Connect Jira, repositories, or other tools to unlock team workflows.</p>
            </div>
          </div>

          <div className="access-footer-link">
            <Link href="/connections">
              <span>View connections</span>
              <ArrowRightIcon size={14} />
            </Link>
          </div>
        </div>
      </div>
    </details>
  );
}

function RunningWorkflowCard({ card }: { card: Card }) {
  const stage = StageText();
  return (
    <div className="working-card">
      <div className="working-card-head">
        <div>
          <h3>{card.label}</h3>
          {card.detail && <p>{card.detail}</p>}
        </div>
        <span className="status-pill running">
          <SpinnerIcon size={12} className="spin" />
          In progress
        </span>
      </div>
      <div className="working-active-row">
        <span className="working-active-left">
          <SpinnerIcon size={14} className="spin" />
          <span>{stage || "Preparing a response…"}</span>
        </span>
        <span className="working-now">Now</span>
      </div>
    </div>
  );
}

function Items({ card }: { card: Card }) {
  if (!card.items?.length) return null;
  return (
    <ol className="tool-items">
      {card.items.map((item, i) => (
        <li key={`${item.title}-${i}`}>
          {item.link ? (
            <a href={item.link} target="_blank" rel="noreferrer noopener">
              {item.title}
            </a>
          ) : (
            <span className="tool-item-title">{item.title}</span>
          )}
          {item.meta && <small className="tool-meta"> · {item.meta}</small>}
          {item.text && <p>{item.text}</p>}
        </li>
      ))}
    </ol>
  );
}

function Facts({ card }: { card: Card }) {
  if (!card.facts?.length) return null;
  return (
    <dl className="tool-facts">
      {card.facts.map(([k, v], i) => (
        <div key={`${k}-${i}`}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function ToolMark({ status }: { status: Card["status"] }) {
  if (status === "running") {
    return (
      <span className="tool-mark tool-running" aria-label="running">
        <SpinnerIcon size={13} className="spin" />
      </span>
    );
  }
  if (status === "done") {
    return (
      <span className="tool-mark tool-done" aria-label="done">
        <CheckIcon size={14} />
      </span>
    );
  }
  return (
    <span className={`tool-mark tool-${status}`} aria-label={status}>
      {status === "failed" ? "✕" : "■"}
    </span>
  );
}

function ToolCard({ name, card, rawResult }: { name: string; card: Card; rawResult?: string }) {
  if (name === "whoami" && card.status === "done") {
    const parsed = parseResult(rawResult);
    if (parsed && !parsed.error) return <AccessOverviewCard raw={parsed} />;
  }

  if (card.kind === "workflow" && card.status === "running") {
    return <RunningWorkflowCard card={card} />;
  }

  const head = (
    <>
      <ToolMark status={card.status} />
      <span className="tool-label">{card.label}</span>
      {card.detail && <span className="tool-detail">{card.detail}</span>}
    </>
  );
  const hasBody = !!(card.items?.length || card.facts?.length || card.preview || card.link);
  if (!hasBody) return <div className={`tool-card tool-${card.kind}`}>{head}</div>;
  return (
    <details className={`tool-card tool-${card.kind}`} open={card.kind === "workflow" && card.status !== "running"}>
      <summary>
        {head}
        <ChevronDownIcon size={14} className="tool-chevron" aria-hidden="true" />
      </summary>
      <div className="tool-body">
        <Facts card={card} />
        <Items card={card} />
        {card.preview && <pre className="tool-preview">{card.preview}</pre>}
        {card.link && (
          <a
            className="tool-link"
            href={card.link.href}
            target={card.link.href.startsWith("/") ? undefined : "_blank"}
            rel="noreferrer noopener"
          >
            {card.link.label}
          </a>
        )}
      </div>
    </details>
  );
}

export function ToolCards() {
  useRenderTool({
    name: "*",
    render: (props: { name: string; parameters: unknown; status: string; result?: string }) => (
      <ToolCard
        name={props.name}
        rawResult={props.result}
        card={toolCard(props.name, props.parameters, props.status, props.result)}
      />
    ),
  });
  return null;
}
