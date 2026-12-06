// Artifact selection comments, single-artifact chat attachment, and prompt formatting.
// No React: unit-tested in tests/artifactComments.test.ts.

import type { StarterSuggestion } from "./starters.ts";

export type LineRange = { start: number; end: number };

export type ArtifactSummary = {
  name: string;
  version: number;
  created_at?: string;
  content_type?: string;
  size?: number;
  versions?: number[];
  /** A team artifact's team (DEC-0030): written by the platform, readable by the team's members, never deleted here. */
  team?: string;
  kind?: string;
  state?: string;
  title?: string;
};

export type AttachedArtifact = {
  name: string;
  team?: string;
};

/**
 * One artifact's key in this browser (comments, attachment, the `?artifact=` link): its name for the user's own,
 * `<team>/<name>` for a team artifact. Neither a name nor a team holds a "/".
 */
export function artifactKey(artifact: { name: string; team?: string | null }): string {
  return artifact.team ? `${artifact.team}/${artifact.name}` : artifact.name;
}

export function parseArtifactKey(key: string): AttachedArtifact {
  const slash = key.indexOf("/");
  return slash < 0 ? { name: key } : { team: key.slice(0, slash), name: key.slice(slash + 1) };
}

/** The BFF path that reads (or, for the user's own, deletes) one artifact. */
export function artifactPath(artifact: AttachedArtifact): string {
  const path = `/api/artifacts/${encodeURIComponent(artifact.name)}`;
  return artifact.team ? `${path}?team=${encodeURIComponent(artifact.team)}` : path;
}

export type ArtifactComment = {
  id: string;
  artifactName: string;
  artifactVersion?: number;
  /** Exact text excerpt selected by the user in the document. */
  quote: string;
  /** 1-based line number range in the raw document when resolvable. */
  lineRange?: LineRange;
  /** The user's note / comment about the selection. */
  note: string;
  createdAt: string;
  updatedAt?: string;
};

/** Browser storage key for document comments, scoped by the user's Subject ID (IAP sub / user_id). */
export function commentsStorageKey(userId: string | null | undefined): string | null {
  const id = userId?.trim();
  return id ? `sdlc_artifact_comments:${id}` : null;
}

/** Parse persisted comments safely, dropping any malformed entries. */
export function parseStoredComments(raw: string | null): ArtifactComment[] {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is ArtifactComment => {
      if (!item || typeof item !== "object") return false;
      const c = item as Record<string, unknown>;
      return (
        typeof c.id === "string" &&
        typeof c.artifactName === "string" &&
        typeof c.quote === "string" &&
        typeof c.note === "string" &&
        typeof c.createdAt === "string"
      );
    });
  } catch {
    return [];
  }
}

/** Format a 1-based line range as "L14" or "L14–L18". */
export function formatLineRange(range?: LineRange): string {
  if (!range) return "";
  return range.start === range.end ? `L${range.start}` : `L${range.start}–L${range.end}`;
}

/**
 * Best-effort 1-based line range lookup for a selected text snippet inside raw document text.
 * Checks exact match first, then falls back to line-by-line trimmed substring matching for rendered Markdown.
 */
export function findLineRange(content: string, quote: string): LineRange | undefined {
  const snippet = quote.trim();
  if (!content || !snippet) return undefined;

  const normalizedContent = content.replace(/\r\n/g, "\n");
  const normalizedSnippet = snippet.replace(/\r\n/g, "\n");

  const exactIdx = normalizedContent.indexOf(normalizedSnippet);
  if (exactIdx >= 0) {
    const start = normalizedContent.slice(0, exactIdx).split("\n").length;
    const end = start + normalizedSnippet.split("\n").length - 1;
    return { start, end };
  }

  // Rendered Markdown omits syntax markers (#, **, `, -, 1.), so match first/last non-empty lines loosely.
  const sourceLines = normalizedContent.split("\n");
  const quoteLines = normalizedSnippet
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
  if (!quoteLines.length) return undefined;

  const stripMd = (line: string) =>
    line
      .replace(/^\s*(?:#{1,6}\s+|[-*+]\s+|\d+\.\s+|>\s*)/, "")
      .replace(/[*_`~]/g, "")
      .trim();

  const first = quoteLines[0];
  const last = quoteLines[quoteLines.length - 1];
  const startIdx = sourceLines.findIndex((line) => stripMd(line).includes(first));
  if (startIdx < 0) return undefined;

  if (quoteLines.length === 1) return { start: startIdx + 1, end: startIdx + 1 };

  for (let i = startIdx; i < sourceLines.length; i++) {
    if (stripMd(sourceLines[i]).includes(last)) {
      return { start: startIdx + 1, end: i + 1 };
    }
  }
  return { start: startIdx + 1, end: startIdx + 1 };
}

/** Short excerpt for compact chips and comment previews. */
export function truncateExcerpt(text: string, maxLen = 60): string {
  const singleLine = text.replace(/\s+/g, " ").trim();
  if (singleLine.length <= maxLen) return singleLine;
  return `${singleLine.slice(0, maxLen - 1).trimEnd()}…`;
}

/** Return comments belonging to a given artifact, ordered by document line then creation time. */
export function commentsForArtifact(comments: ArtifactComment[], artifactName: string): ArtifactComment[] {
  return comments
    .filter((c) => c.artifactName === artifactName)
    .sort((a, b) => {
      const la = a.lineRange?.start ?? Number.MAX_SAFE_INTEGER;
      const lb = b.lineRange?.start ?? Number.MAX_SAFE_INTEGER;
      if (la !== lb) return la - lb;
      return a.createdAt.localeCompare(b.createdAt);
    });
}

/**
 * Drop an artifact's comments once they have been sent to user_agent in a chat message: from then on they live in
 * that chat session, not in the browser. Returns the original array when the artifact has none.
 */
export function withoutCommentsFor(comments: ArtifactComment[], artifactName: string): ArtifactComment[] {
  const next = comments.filter((c) => c.artifactName !== artifactName);
  return next.length === comments.length ? comments : next;
}

/** Update the note of an existing comment. Returns the original array when unchanged or blank. */
export function updateCommentNote(
  comments: ArtifactComment[],
  id: string,
  note: string,
  now?: string,
): ArtifactComment[] {
  const trimmed = note.trim();
  if (!trimmed) return comments;
  const target = comments.find((c) => c.id === id);
  if (!target || target.note === trimmed) return comments;
  const updatedAt = now ?? new Date().toISOString();
  return comments.map((c) => (c.id === id ? { ...c, note: trimmed, updatedAt } : c));
}

/** Find an existing comment covering a 1-based line number (prefers exact single-line match, then any covering range). */
export function findCommentForLine(
  comments: ArtifactComment[],
  lineNum: number,
): ArtifactComment | undefined {
  return (
    comments.find((c) => c.lineRange?.start === lineNum && c.lineRange?.end === lineNum) ??
    comments.find((c) => c.lineRange && lineNum >= c.lineRange.start && lineNum <= c.lineRange.end)
  );
}

/** Render an attached artifact and all of its comments (if any) as a structured Markdown reference. */
export function formatArtifactReference(
  artifact: AttachedArtifact,
  allComments: ArtifactComment[],
): string {
  const header = artifact.team
    ? `Attached team artifact: **${artifact.name}** of team **${artifact.team}** (read it with artifact_read and team "${artifact.team}")`
    : `Attached artifact: **${artifact.name}**`;
  const docComments = commentsForArtifact(allComments, artifactKey(artifact));
  if (!docComments.length) return header;

  const blocks = docComments.map((c) => {
    const loc = formatLineRange(c.lineRange);
    const label = loc ? `(${loc})` : "(selection)";
    const quoted = c.quote
      .trim()
      .split("\n")
      .map((line) => `  > ${line}`)
      .join("\n");
    return `- ${label}:\n${quoted}\n  Comment: ${c.note.trim()}`;
  });
  return `${header}\n\nComments on **${artifact.name}**:\n${blocks.join("\n\n")}`;
}

/**
 * Combine an optional starter suggestion, an optional single attached artifact (with all its comments),
 * and the user's prompt. Always returns "" when the user has not typed a prompt.
 */
export function buildPromptMessage(
  starter: StarterSuggestion | null,
  artifact: AttachedArtifact | null,
  allComments: ArtifactComment[],
  text: string,
): string {
  const trimmed = text.trim();
  if (!trimmed) return "";
  const sections: string[] = [];
  if (starter) sections.push(starter.prompt);
  if (artifact) sections.push(formatArtifactReference(artifact, allComments));
  sections.push(trimmed);
  return sections.join("\n\n");
}
