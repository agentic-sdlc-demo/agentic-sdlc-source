// What each connection provider needs, and how a sign-in check reads (FR-CONN-001). No React: unit-tested in
// tests/connections.test.ts.

export type Provider = { name: string; system?: string; edition: string };
export type Connection = { provider: string; account?: string | null; saved_at?: string; status?: string };
export type ConnectionListing = { connections: Connection[]; providers: Record<string, Provider> };
export type ConnectionsSummary = { connected: number; total: number; names: string[]; labels: string[] };
export type Check = { status?: string; account?: string | null; reason?: string };

export type Fields = {
  account: { label: string; required: boolean; hint: string } | null;
  baseUrl: { label: string; hint: string } | null;
  token: string;
};

/** The form for one provider: what it signs in with. */
export function fieldsFor(provider: Provider | undefined): Fields {
  const system = provider?.system ?? "";
  const dataCenter = provider?.edition === "data_center";
  const baseUrl = dataCenter
    ? { label: "Server URL", hint: "Your server's https:// address, such as https://jira.example.com." }
    : null;
  if (system === "jira" || system === "confluence") {
    return dataCenter
      ? { account: null, baseUrl, token: "Personal access token" }
      : {
          account: { label: "Atlassian account email", required: true, hint: "The email you sign in to Atlassian with." },
          baseUrl: null,
          token: "API token (id.atlassian.com → Security → API tokens)",
        };
  }
  if (system === "bitbucket" && !dataCenter) {
    return {
      account: {
        label: "Username (only for an app password)",
        required: false,
        hint: "Leave empty for an access token; give your Bitbucket username for an app password.",
      },
      baseUrl: null,
      token: "Access token or app password",
    };
  }
  return { account: null, baseUrl, token: system === "github" ? "Personal access token (fine-grained or classic)" : "Personal access token" };
}

const REASONS: Record<string, string> = {
  unauthorized: "the token was not accepted",
  forbidden: "the token lacks the rights to sign in",
  invalid: "the sign-in details are incomplete",
};

const SYSTEM_LABELS: Record<string, string> = {
  jira: "Jira",
  github: "GitHub",
  bitbucket: "Bitbucket",
  confluence: "Confluence",
};

/** One line for the result of a sign-in check. */
export function describeCheck(check: Check): string {
  if (check.status === "ok") return check.account ? `Signed in as ${check.account}` : "Signed in";
  if (check.status === "refused") return `Refused: ${REASONS[check.reason ?? ""] ?? check.reason ?? "unknown reason"}`;
  if (check.status === "untested") return `Not checked: ${check.reason ?? "nothing to test against"}`;
  return "Unknown";
}

/** Count configured providers and how many of them the user has connected. */
export function summarizeConnections(listing: ConnectionListing): ConnectionsSummary {
  const providers = listing.providers ?? {};
  const connections = listing.connections ?? [];
  const total = Object.keys(providers).length;
  const seen = new Set<string>();
  const matched: { id: string; provider?: Provider }[] = [];
  for (const conn of connections) {
    if (conn.provider && !seen.has(conn.provider) && (total === 0 || conn.provider in providers)) {
      seen.add(conn.provider);
      matched.push({ id: conn.provider, provider: providers[conn.provider] });
    }
  }
  const systemCounts = new Map<string, number>();
  for (const item of matched) {
    const sys = item.provider?.system;
    if (sys) systemCounts.set(sys, (systemCounts.get(sys) ?? 0) + 1);
  }
  const names = matched.map((item) => item.provider?.name ?? item.id);
  const labels = matched.map((item) => {
    const sys = item.provider?.system;
    if (sys && systemCounts.get(sys) === 1 && sys in SYSTEM_LABELS) return SYSTEM_LABELS[sys];
    return item.provider?.name ?? item.id;
  });
  return { connected: seen.size, total, names, labels };
}

/** One-line summary for the home composer footer. */
export function formatConnectionsSummary(summary: ConnectionsSummary, maxLabels = 3): string {
  if (summary.connected <= 0) return "No active connections";
  const count = `${summary.connected} ${summary.connected === 1 ? "connection" : "connections"}`;
  if (!summary.labels.length) return count;
  const shown = summary.labels.slice(0, maxLabels);
  const overflow = summary.labels.length - shown.length;
  const list = overflow > 0 ? `${shown.join(", ")} +${overflow}` : shown.join(", ");
  return `${count} · ${list}`;
}
