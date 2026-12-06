import assert from "node:assert/strict";
import { test } from "node:test";

import { applyLabel, describeAnswer, type Finding, groupFindings, initialChoice, reviewAnswer, reviewerLabel } from "../lib/questions.ts";

const f = (id: string, severity: string, reviewer = "review-clarity"): Finding => ({ id, severity, reviewer, location: "Goals", problem: "p", suggestion: "s" });
const FINDINGS = [f("F1", "blocker"), f("F2", "major", "review-technical-detail"), f("F3", "nit"), f("F4", "weird")];

test("findings are grouped by severity, most serious first, minor ones collapsed", () => {
  const groups = groupFindings(FINDINGS);
  assert.deepEqual(groups.map((g) => [g.label, g.findings.map((x) => x.id), g.open]), [
    ["Must fix", ["F1"], true],
    ["Should fix", ["F2"], true],
    ["Minor", ["F3", "F4"], false], // an unknown severity counts as minor
  ]);
  assert.deepEqual(groupFindings([f("F1", "nit")]).map((g) => g.label), ["Minor"]);
});

test("must-fix and should-fix findings start ticked", () => {
  assert.deepEqual([...initialChoice(FINDINGS)], ["F1", "F2"]);
});

test("reviewers are named in words", () => {
  assert.equal(reviewerLabel(FINDINGS[1]), "Technical detail");
  assert.equal(reviewerLabel({ ...FINDINGS[0], reviewer_name: "Clarity for a new reader" }), "Clarity for a new reader");
});

test("the answer keeps the workflow's protocol", () => {
  assert.equal(reviewAnswer(FINDINGS, new Set(["F2", "F1"]), "  keep it short "), "F1, F2 — keep it short");
  assert.equal(reviewAnswer(FINDINGS, new Set(["F3"]), ""), "F3");
  assert.equal(reviewAnswer(FINDINGS, new Set(), "only my note"), "only my note");
  assert.equal(reviewAnswer(FINDINGS, new Set(), " "), "keep");
});

test("the apply button says what will happen", () => {
  assert.equal(applyLabel(2, ""), "Revise with 2 changes");
  assert.equal(applyLabel(1, "x"), "Revise with 1 change and my notes");
  assert.equal(applyLabel(0, "x"), "Revise with my notes");
  assert.equal(applyLabel(0, ""), "Choose findings or add a note");
});

test("recorded answers read as sentences", () => {
  assert.equal(describeAnswer("review_findings", JSON.stringify("F1, F2 — keep it short")), "You asked for 2 changes (F1, F2) with your note: “keep it short”.");
  assert.equal(describeAnswer("review_findings", "F1, F2, F3, F4, F5"), "You asked for 5 changes (F1, F2, F3 and 2 more).");
  assert.equal(describeAnswer("review_findings", "keep"), "You kept the document as it is.");
  assert.equal(describeAnswer("review_findings", "stop"), "You kept the document as it is.");
  assert.equal(describeAnswer("review_findings", "all"), "You asked for every finding to be applied.");
  assert.equal(describeAnswer("team_scope", "yes", "payments"), "You switched the chat to payments.");
  assert.equal(describeAnswer("team_scope", "no"), "You kept the chat's team.");
  assert.equal(describeAnswer("artifact_approval", "yes"), "You approved it.");
  assert.equal(describeAnswer("record_confirmation", "yes"), "You confirmed the record.");
  assert.equal(describeAnswer("record_confirmation", "no"), "You did not confirm the record.");
  assert.equal(describeAnswer("merge_wait", "cancel"), "You stopped here; the pull request stays open.");
  assert.equal(describeAnswer("feature_approval", JSON.stringify({ approve: true, epic: "PAY-5" })), "You approved it under epic PAY-5.");
  assert.equal(describeAnswer("feature_approval", JSON.stringify({ approve: false })), "You did not approve it yet.");
  assert.equal(describeAnswer(undefined, "blue"), "You answered: blue");
});
