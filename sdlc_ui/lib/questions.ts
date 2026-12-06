// What a workflow's question shows and what the user's answer means in words (FR-HUM-001, FR-SDLC-004).
// No React: unit-tested in tests/questions.test.ts. The answers sent back keep the workflow's protocol: finding IDs
// and a note ("F1, F3 — note"), "keep", "yes"/"no", "merged"/"cancel", or the feature approval object.

export type Finding = {
  id: string;
  reviewer: string;
  reviewer_name?: string;
  severity: string;
  location: string;
  problem: string;
  suggestion: string;
};

export type Group = { severity: string; label: string; hint: string; findings: Finding[]; open: boolean };

const GROUPS: [string, string, string][] = [
  ["blocker", "Must fix", "The document is wrong or unusable without these."],
  ["major", "Should fix", "Worth fixing before you approve."],
  ["nit", "Minor", "Polish; fine to leave."],
];

// Findings grouped by severity, most serious first; minor ones start collapsed.
export function groupFindings(findings: Finding[]): Group[] {
  const known = new Set(GROUPS.map(([s]) => s));
  return GROUPS.map(([severity, label, hint]) => ({
    severity,
    label,
    hint,
    findings: findings.filter((f) => (known.has(f.severity) ? f.severity : "nit") === severity),
    open: severity !== "nit",
  })).filter((g) => g.findings.length);
}

export const initialChoice = (findings: Finding[]) =>
  new Set(findings.filter((f) => f.severity === "blocker" || f.severity === "major").map((f) => f.id));

export function reviewerLabel(f: Finding): string {
  if (f.reviewer_name) return f.reviewer_name;
  const name = f.reviewer.replace(/^review-/, "").replace(/-/g, " ");
  return name.charAt(0).toUpperCase() + name.slice(1);
}

// The answer the review step understands: the chosen IDs and the user's note, or "keep".
export function reviewAnswer(findings: Finding[], chosen: Set<string>, note: string): string {
  const ids = findings.filter((f) => chosen.has(f.id)).map((f) => f.id);
  const text = note.trim();
  if (!ids.length && !text) return "keep";
  return [ids.join(", "), text].filter(Boolean).join(" — ");
}

export function applyLabel(count: number, note: string): string {
  if (!count) return note.trim() ? "Revise with my notes" : "Choose findings or add a note";
  return `Revise with ${count} ${count === 1 ? "change" : "changes"}${note.trim() ? " and my notes" : ""}`;
}

const list = (ids: string[]) => (ids.length <= 3 ? ids.join(", ") : `${ids.slice(0, 3).join(", ")} and ${ids.length - 3} more`);

// The recorded answer, in words.
export function describeAnswer(kind: string | undefined, result: string | undefined, to?: string): string {
  let value: unknown = result ?? "";
  try {
    value = JSON.parse(String(result));
  } catch {
    /* plain text */
  }
  if (value && typeof value === "object" && "approve" in (value as object)) {
    const a = value as { approve?: boolean; epic?: string; create_epic?: boolean };
    if (!a.approve) return "You did not approve it yet.";
    return `You approved it${a.epic ? ` under epic ${a.epic}` : a.create_epic ? " with a new epic" : ""}.`;
  }
  const text = typeof value === "string" ? value.trim() : JSON.stringify(value);
  const word = text.toLowerCase();
  if (kind === "review_findings") {
    if (["keep", "stop", "none", "done", "no", ""].includes(word)) return "You kept the document as it is.";
    if (word.startsWith("all")) return "You asked for every finding to be applied.";
    const ids = text.match(/\bF\d+\b/g) ?? [];
    const note = text.includes("—") ? text.slice(text.indexOf("—") + 1).trim() : ids.length ? "" : text;
    const parts = [ids.length ? `You asked for ${ids.length === 1 ? "1 change" : `${ids.length} changes`} (${list(ids)})` : "You asked for changes"];
    if (note) parts.push(`with your note: “${note.length > 140 ? `${note.slice(0, 139)}…` : note}”`);
    return `${parts.join(" ")}.`;
  }
  if (kind === "team_scope") return word === "yes" ? `You switched the chat to ${to ?? "the new team"}.` : "You kept the chat's team.";
  if (kind === "artifact_approval") return word === "yes" ? "You approved it." : "You did not approve it.";
  if (kind === "record_confirmation") return word === "yes" ? "You confirmed the record." : "You did not confirm the record.";
  if (kind === "merge_wait") return word.startsWith("cancel") ? "You stopped here; the pull request stays open." : "You said it is merged.";
  return text ? `You answered: ${text}` : "Answered.";
}
