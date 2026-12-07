"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import {
  BookIcon,
  CheckIcon,
  GitBranchIcon,
  GridIcon,
  KeyIcon,
  LinkIcon,
  ShieldIcon,
} from "@/components/Icons";
import { useWorkspace } from "@/components/WorkspaceContext";
import { api, formatWhen } from "@/lib/client";
import { type Check, type ConnectionListing, describeCheck } from "@/lib/connections";

function providerCategory(system?: string): { label: string; icon: typeof GitBranchIcon } {
  if (system === "confluence") return { label: "Knowledge", icon: BookIcon };
  if (system === "jira") return { label: "Issue tracking", icon: GridIcon };
  return { label: "Source control", icon: GitBranchIcon };
}

// The user's own connections to downstream systems (FR-CONN-001). Tokens are entered on each provider's page,
// never in a chat; "Test" signs in with the stored token and says as whom.
export default function ConnectionsPage() {
  const { refreshConnections, notifyError, dismissNotificationByKey } = useWorkspace();
  const [listing, setListing] = useState<ConnectionListing | null>(null);
  const [checks, setChecks] = useState<Record<string, Check | "testing">>({});
  const [loadFailed, setLoadFailed] = useState(false);

  const refresh = useCallback(() => {
    api<ConnectionListing>("/api/connections").then(
      (data) => {
        setListing(data);
        setLoadFailed(false);
        dismissNotificationByKey("connections-load");
      },
      (e: unknown) => {
        setLoadFailed(true);
        notifyError(e, { title: "Unable to load connections", dedupeKey: "connections-load", durationMs: 0 });
      },
    );
  }, [dismissNotificationByKey, notifyError]);
  useEffect(refresh, [refresh]);
  useEffect(() => () => dismissNotificationByKey("connections-load"), [dismissNotificationByKey]);

  const revoke = async (provider: string) => {
    if (!window.confirm(`Remove your ${provider} connection? It stops being used at once.`)) return;
    try {
      await api(`/api/connections/${provider}`, { method: "DELETE" });
    } catch (e) {
      notifyError(e, { title: "Unable to remove connection" });
      return;
    }
    setChecks(({ [provider]: _, ...rest }) => rest);
    refresh();
    refreshConnections();
  };

  const test = async (provider: string) => {
    setChecks((c) => ({ ...c, [provider]: "testing" }));
    try {
      const result = await api<Check>(`/api/connections/${provider}/test`, { method: "POST" });
      setChecks((c) => ({ ...c, [provider]: result }));
    } catch (e) {
      setChecks(({ [provider]: _, ...rest }) => rest);
      notifyError(e, { title: "Connection test failed" });
    }
  };

  const providers = listing ? Object.entries(listing.providers) : [];
  const totalCount = providers.length;
  const connectedCount = listing?.connections.length ?? 0;
  const pct = totalCount > 0 ? Math.min(100, Math.round((connectedCount / totalCount) * 100)) : 0;

  return (
    <main className="content-page">
      <div className="page-intro">
        <h1>Connect your tools. Unlock more.</h1>
        <p className="page-subtitle">
          Give your agents the context and capabilities they need to move work forward.
        </p>
      </div>

      <div className="two-col-layout connections-layout">
        <section className="panel-card">
          <div className="panel-card-head">
            <h2>Available integrations</h2>
            <span className="panel-card-meta">
              {listing ? `${totalCount} provider${totalCount === 1 ? "" : "s"}` : loadFailed ? "Unavailable" : "Loading…"}
            </span>
          </div>

          {listing === null ? (
            <div className="panel-loading">{loadFailed ? "Unable to load providers." : "Loading providers…"}</div>
          ) : (
            <ul className="integrations-list">
              {providers.map(([id, provider]) => {
                const mine = listing.connections.find((c) => c.provider === id);
                const check = checks[id];
                const { label: category, icon: CategoryIcon } = providerCategory(provider.system);
                return (
                  <li key={id} className="integration-row">
                    <span className="integration-icon">
                      <CategoryIcon size={17} />
                    </span>

                    <div className="integration-info">
                      <strong>{provider.name}</strong>
                      <span className="integration-sub">
                        {mine
                          ? `${category}${mine.account ? ` · ${mine.account}` : ""}${mine.saved_at ? ` · ${formatWhen(mine.saved_at)}` : ""}`
                          : category}
                      </span>
                      {check && (
                        <span
                          className={`check-inline ${check === "testing" ? "" : `check-${check.status}`}`}
                          role="status"
                        >
                          {check === "testing" ? "Testing…" : describeCheck(check)}
                        </span>
                      )}
                    </div>

                    <div className="integration-right">
                      <span className={`conn-status ${mine ? "connected" : ""}`}>
                        <span className="conn-dot" aria-hidden="true" />
                        <span>{mine ? "Connected" : "Not connected"}</span>
                      </span>

                      <div className="integration-actions">
                        {mine && (
                          <button
                            type="button"
                            className="btn-ghost btn-sm"
                            onClick={() => test(id)}
                            disabled={check === "testing"}
                          >
                            Test
                          </button>
                        )}
                        <Link href={`/connections/${id}`} className="btn-tinted btn-sm">
                          {mine ? "Replace" : "Connect"}
                        </Link>
                        {mine && (
                          <button
                            type="button"
                            className="btn-ghost btn-sm danger"
                            onClick={() => revoke(id)}
                          >
                            Remove
                          </button>
                        )}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <aside className="guide-card">
          <div className="guide-emblem">
            <LinkIcon size={22} />
          </div>
          <h3>Your workspace, connected</h3>
          <p className="guide-copy">
            Connect a provider to let agents find knowledge and work with your systems.
          </p>

          <div className="conn-metric">
            <strong>{connectedCount}</strong>
            <span>/ {totalCount || 8} connected</span>
          </div>
          <div className="progress-track" aria-hidden="true">
            <div className="progress-fill" style={{ width: `${pct}%` }} />
          </div>

          <ul className="guide-features">
            <li>
              <span className="guide-feature-icon">
                <ShieldIcon size={15} />
              </span>
              <div>
                <strong>Stored securely</strong>
                <p>Credentials are stored encrypted at rest.</p>
              </div>
            </li>
            <li>
              <span className="guide-feature-icon">
                <CheckIcon size={15} />
              </span>
              <div>
                <strong>Checked on save</strong>
                <p>Your connection is validated when you save it.</p>
              </div>
            </li>
            <li>
              <span className="guide-feature-icon">
                <KeyIcon size={15} />
              </span>
              <div>
                <strong>Ready for your teams</strong>
                <p>Available tools depend on your team configuration.</p>
              </div>
            </li>
          </ul>
        </aside>
      </div>
    </main>
  );
}
