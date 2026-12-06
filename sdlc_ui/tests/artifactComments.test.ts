import assert from "node:assert/strict";
import { test } from "node:test";

import {
  artifactKey,
  artifactPath,
  parseArtifactKey,
  type ArtifactComment,
  buildPromptMessage,
  commentsForArtifact,
  commentsStorageKey,
  findCommentForLine,
  findLineRange,
  formatArtifactReference,
  formatLineRange,
  parseStoredComments,
  truncateExcerpt,
  updateCommentNote,
  withoutCommentsFor,
} from "../lib/artifactComments.ts";
import { startersFor } from "../lib/starters.ts";

const SAMPLE_DOC = `# Payment Retry Service

## Goals

- Persist incoming webhook events before processing.
- Retry failed deliveries with **exponential backoff**.
- Guarantee idempotency using \`event_id\`.
`;

const COMMENT_A: ArtifactComment = {
  id: "c1",
  artifactName: "design.md",
  artifactVersion: 1,
  quote: "Persist incoming webhook events before processing.",
  lineRange: { start: 5, end: 5 },
  note: "Specify whether events go to Cloud Tasks or Pub/Sub.",
  createdAt: "2026-12-01T10:00:00Z",
};

const COMMENT_B: ArtifactComment = {
  id: "c2",
  artifactName: "design.md",
  artifactVersion: 1,
  quote: "Retry failed deliveries with exponential backoff.",
  lineRange: { start: 6, end: 6 },
  note: "Make retry cap configurable.",
  createdAt: "2026-12-01T09:59:00Z",
};

const OTHER_DOC_COMMENT: ArtifactComment = {
  id: "c3",
  artifactName: "plan.md",
  artifactVersion: 2,
  quote: "Roll out gradually.",
  lineRange: { start: 3, end: 3 },
  note: "Add canary step.",
  createdAt: "2026-12-01T10:05:00Z",
};

test("comment storage keys are scoped by Subject ID", () => {
  assert.equal(commentsStorageKey("1001"), "sdlc_artifact_comments:1001");
  assert.equal(commentsStorageKey(""), null);
  assert.equal(commentsStorageKey(undefined), null);
});

test("findLineRange locates exact and Markdown-rendered excerpts", () => {
  assert.deepEqual(findLineRange(SAMPLE_DOC, "Persist incoming webhook events before processing."), {
    start: 5,
    end: 5,
  });
  assert.deepEqual(findLineRange(SAMPLE_DOC, "Retry failed deliveries with exponential backoff."), {
    start: 6,
    end: 6,
  });
  assert.deepEqual(
    findLineRange(
      SAMPLE_DOC,
      "Persist incoming webhook events before processing.\nRetry failed deliveries with exponential backoff.",
    ),
    { start: 5, end: 6 },
  );
  assert.equal(findLineRange(SAMPLE_DOC, "nonexistent text"), undefined);
  assert.equal(formatLineRange({ start: 5, end: 5 }), "L5");
  assert.equal(formatLineRange({ start: 5, end: 8 }), "L5–L8");
});

test("storage parsers ignore invalid JSON and malformed rows", () => {
  assert.deepEqual(parseStoredComments(null), []);
  assert.deepEqual(parseStoredComments("not-json"), []);
  assert.deepEqual(parseStoredComments(JSON.stringify([COMMENT_A, { id: 123 }])), [COMMENT_A]);
});

test("formatArtifactReference works with zero comments and includes all comments for that artifact only", () => {
  const withoutComments = formatArtifactReference({ name: "design.md" }, [OTHER_DOC_COMMENT]);
  assert.equal(withoutComments, "Attached artifact: **design.md**");

  const ordered = commentsForArtifact([COMMENT_B, OTHER_DOC_COMMENT, COMMENT_A], "design.md");
  assert.deepEqual(
    ordered.map((c) => c.id),
    ["c1", "c2"],
  );

  const withComments = formatArtifactReference(
    { name: "design.md" },
    [COMMENT_B, OTHER_DOC_COMMENT, COMMENT_A],
  );
  assert.match(withComments, /^Attached artifact: \*\*design\.md\*\*/);
  assert.match(withComments, /Comments on \*\*design\.md\*\*:/);
  assert.match(withComments, /\(L5\):/);
  assert.match(withComments, /\(L6\):/);
  assert.ok(!withComments.includes("plan.md"));
});

test("buildPromptMessage combines starter, single artifact with comments, and requires user prompt", () => {
  const starter = startersFor("payments", ["artifact_save", "control_publish"]).find((s) => s.id === "draft-design")!;
  const artifact = { name: "design.md" };

  assert.equal(buildPromptMessage(starter, artifact, [COMMENT_A], "   "), "");
  assert.equal(buildPromptMessage(null, artifact, [], ""), "");

  const withStarter = buildPromptMessage(starter, artifact, [COMMENT_A], "Update the retry design.");
  assert.ok(withStarter.startsWith("Let's draft a design specification for payments.\n\nAttached artifact: **design.md**"));
  assert.ok(withStarter.includes("Specify whether events go to Cloud Tasks or Pub/Sub."));
  assert.ok(withStarter.endsWith("\n\nUpdate the retry design."));

  const withoutComments = buildPromptMessage(null, artifact, [], "Summarize this design.");
  assert.equal(withoutComments, "Attached artifact: **design.md**\n\nSummarize this design.");
});

test("comments sent in a chat are cleared for that artifact only", () => {
  const all = [COMMENT_A, OTHER_DOC_COMMENT, COMMENT_B];
  const sent = buildPromptMessage(null, { name: "design.md" }, all, "Revise it.");
  assert.ok(sent.includes("Make retry cap configurable."));

  const left = withoutCommentsFor(all, "design.md");
  assert.deepEqual(left, [OTHER_DOC_COMMENT]);
  assert.deepEqual(parseStoredComments(JSON.stringify(left)), [OTHER_DOC_COMMENT]);
  // An artifact without comments leaves the same array (no needless storage write)
  assert.equal(withoutCommentsFor(left, "design.md"), left);
});

test("truncateExcerpt collapses whitespace and caps length", () => {
  assert.equal(truncateExcerpt("  hello\n   world  ", 20), "hello world");
  assert.equal(truncateExcerpt("a".repeat(20), 10), "aaaaaaaaa…");
});

test("updateCommentNote edits matching comment, ignores blank or unchanged notes, and flows into chat reference", () => {
  const initial = [COMMENT_A, COMMENT_B];

  // Blank note or unknown id returns the exact same reference
  assert.equal(updateCommentNote(initial, "c1", "   ", "2026-12-01T12:00:00Z"), initial);
  assert.equal(updateCommentNote(initial, "missing", "New note", "2026-12-01T12:00:00Z"), initial);
  assert.equal(updateCommentNote(initial, "c1", COMMENT_A.note, "2026-12-01T12:00:00Z"), initial);

  const edited = updateCommentNote(initial, "c1", "  Use Pub/Sub with dead-letter topic.  ", "2026-12-01T12:00:00Z");
  assert.notEqual(edited, initial);
  assert.equal(edited[0].note, "Use Pub/Sub with dead-letter topic.");
  assert.equal(edited[0].updatedAt, "2026-12-01T12:00:00Z");
  assert.equal(edited[0].createdAt, COMMENT_A.createdAt);
  assert.equal(edited[1], COMMENT_B);

  // Survives JSON persistence and updates formatted chat attachment
  assert.deepEqual(parseStoredComments(JSON.stringify(edited)), edited);
  const ref = formatArtifactReference({ name: "design.md" }, edited);
  assert.ok(ref.includes("Comment: Use Pub/Sub with dead-letter topic."));
  assert.ok(!ref.includes("Cloud Tasks"));
});

test("findCommentForLine matches exact single-line comment first, then any covering range", () => {
  const rangeComment: ArtifactComment = {
    ...COMMENT_B,
    id: "range-4-7",
    lineRange: { start: 4, end: 7 },
  };
  const comments = [rangeComment, COMMENT_A];

  // Line 5 has both an exact single-line comment (COMMENT_A) and a covering range -> prefer exact
  assert.equal(findCommentForLine(comments, 5)?.id, "c1");
  // Line 6 is covered only by the range comment -> returns the range comment
  assert.equal(findCommentForLine(comments, 6)?.id, "range-4-7");
  // Line 2 has no comment -> undefined
  assert.equal(findCommentForLine(comments, 2), undefined);
});

test("a team artifact is keyed, read and attached with its team (DEC-0030)", () => {
  const team = { name: "incident-5xx", team: "sdlc-platform" };
  assert.equal(artifactKey(team), "sdlc-platform/incident-5xx");
  assert.equal(artifactKey({ name: "design-notes" }), "design-notes");
  assert.deepEqual(parseArtifactKey("sdlc-platform/incident-5xx"), team);
  assert.deepEqual(parseArtifactKey("design-notes"), { name: "design-notes" });
  assert.equal(artifactPath(team), "/api/artifacts/incident-5xx?team=sdlc-platform");
  assert.equal(artifactPath({ name: "design-notes" }), "/api/artifacts/design-notes");

  const comments = [
    { id: "1", artifactName: "sdlc-platform/incident-5xx", quote: "5xx", note: "check the rollout", createdAt: "2026-12-06" },
    { id: "2", artifactName: "incident-5xx", quote: "x", note: "my own artifact of the same name", createdAt: "2026-12-06" },
  ];
  const text = formatArtifactReference(team, comments);
  assert.ok(text.startsWith('Attached team artifact: **incident-5xx** of team **sdlc-platform** (read it with artifact_read and team "sdlc-platform")'));
  assert.ok(text.includes("check the rollout") && !text.includes("my own artifact"));
});
