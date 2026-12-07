"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";

import { KeyIcon, ShieldIcon } from "@/components/Icons";
import { useWorkspace } from "@/components/WorkspaceContext";
import { api } from "@/lib/client";
import { type Check, describeCheck, fieldsFor, type Provider } from "@/lib/connections";

// The secure entry page (FR-CONN-005): the token goes from this form to the BFF and user_agent_mcp only, never
// into a chat. connection_start links here. user_agent_mcp signs in with the token before storing it: a token
// the provider refuses is not saved.
export default function ConnectProvider() {
  const { provider } = useParams<{ provider: string }>();
  const { refreshConnections, notifyError, dismissNotificationByKey } = useWorkspace();
  const [info, setInfo] = useState<Provider | undefined>();
  const [secret, setSecret] = useState("");
  const [account, setAccount] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [state, setState] = useState<"idle" | "saving" | "saved">("idle");
  const [result, setResult] = useState<Check | null>(null);

  useEffect(() => {
    const key = `connection-provider-${provider}`;
    api<{ providers: Record<string, Provider> }>("/api/connections").then(
      (listing) => {
        setInfo(listing.providers[provider]);
        dismissNotificationByKey(key);
      },
      (e: unknown) => {
        setInfo(undefined);
        notifyError(e, { title: "Unable to load provider", dedupeKey: key, durationMs: 0 });
      },
    );
    return () => dismissNotificationByKey(key);
  }, [provider, dismissNotificationByKey, notifyError]);
  const fields = fieldsFor(info);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setState("saving");
    try {
      const saved = await api<Check>(`/api/connections/${encodeURIComponent(provider)}`, {
        method: "PUT",
        body: JSON.stringify({
          secret,
          ...(account ? { account } : {}),
          ...(baseUrl ? { base_url: baseUrl } : {}),
        }),
      });
      setSecret("");
      setResult(saved);
      setState("saved");
      refreshConnections();
    } catch (e) {
      setSecret("");
      notifyError(e, { title: "Unable to save connection" });
      setState("idle");
    }
  };

  return (
    <main className="content-page">
      <div className="page-intro">
        <h1>Connect {info?.name ?? provider}</h1>
        <p className="page-subtitle">
          Your token is verified with the provider before saving, stored encrypted at rest, and never shown again.
        </p>
      </div>

      <div className="two-col-layout events-layout">
        <section className="panel-card form-card">
          {state === "saved" ? (
            <div className="saved-state">
              <p className={`inline-banner ${result?.status === "ok" ? "success" : ""}`} role="status">
                Saved. {result ? describeCheck(result) : ""}
              </p>
              <Link href="/connections" className="btn-primary">
                Back to connections
              </Link>
            </div>
          ) : (
            <form className="figma-form" onSubmit={save}>
              {fields.baseUrl && (
                <div className="field-group">
                  <label htmlFor="conn-base-url">{fields.baseUrl.label}</label>
                  <input
                    id="conn-base-url"
                    type="url"
                    required
                    placeholder="https://"
                    value={baseUrl}
                    onChange={(e) => setBaseUrl(e.target.value)}
                  />
                  <small className="field-hint">{fields.baseUrl.hint}</small>
                </div>
              )}

              {fields.account && (
                <div className="field-group">
                  <label htmlFor="conn-account">{fields.account.label}</label>
                  <input
                    id="conn-account"
                    required={fields.account.required}
                    autoComplete="username"
                    value={account}
                    onChange={(e) => setAccount(e.target.value)}
                  />
                  <small className="field-hint">{fields.account.hint}</small>
                </div>
              )}

              <div className="field-group">
                <label htmlFor="conn-token">{fields.token}</label>
                <div className="input-with-icon">
                  <KeyIcon size={15} className="field-icon" />
                  <input
                    id="conn-token"
                    type="password"
                    autoComplete="off"
                    required
                    placeholder="Paste your token"
                    value={secret}
                    onChange={(e) => setSecret(e.target.value)}
                  />
                </div>
              </div>

              <div className="form-divider" />

              <div className="form-actions-row">
                <button
                  type="submit"
                  className="btn-primary btn-full"
                  disabled={state === "saving" || !secret}
                >
                  {state === "saving" ? "Checking and saving…" : "Check and save"}
                </button>
                <Link href="/connections" className="btn-ghost">
                  Cancel
                </Link>
              </div>
            </form>
          )}
        </section>

        <aside className="guide-stack">
          <div className="callout-card">
            <span className="callout-icon">
              <ShieldIcon size={16} />
            </span>
            <div>
              <strong>Encrypted per user</strong>
              <p>
                Tokens belong only to your account and are sent directly from this page to{" "}
                <code>user_agent_mcp</code>, never into chat messages.
              </p>
            </div>
          </div>
        </aside>
      </div>
    </main>
  );
}
