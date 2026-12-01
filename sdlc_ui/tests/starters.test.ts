import assert from "node:assert/strict";
import { test } from "node:test";

import { buildStarterMessage, startersFor } from "../lib/starters.ts";

// Every tool any starter needs: with all of them, every starter is offered.
const ALL = [
  "artifact_save",
  "control_publish",
  "control_status",
  "jira_get_issue",
  "jira_search",
  "knowledge_search",
  "plan_publish",
  "repo_pull_requests",
];

test("starter suggestions provide tailored context prompts and unique ids", () => {
  for (const team of [null, "payments"]) {
    const list = startersFor(team, ALL);
    assert.ok(list.length > 0 && list.length <= 10);
    const ids = new Set(list.map((s) => s.id));
    assert.equal(ids.size, list.length);
    for (const s of list) {
      assert.ok(s.title.trim().length > 0);
      assert.ok(s.prompt.trim().length > 0);
      assert.ok(s.contextPlaceholder.trim().length > 0);
      assert.ok(s.contextHint.trim().length > 0);
      assert.ok(s.needs.length > 0, `${s.id} names the tools it needs`);
    }
  }
});

test("a starter is offered only when the scope's access has every tool it needs", () => {
  // Unknown access (loading, or /api/me failed) offers nothing: deny by default.
  assert.deepEqual(startersFor("payments", null), []);
  assert.deepEqual(startersFor(null, []), []);

  const knowledgeOnly = startersFor("payments", ["knowledge_search"]).map((s) => s.id);
  assert.deepEqual(knowledgeOnly, ["explore-team-knowledge"]);

  // Drafting a team design commits on approval: artifacts alone are not enough in a team's scope.
  const drafting = startersFor("payments", ["artifact_save"]).map((s) => s.id);
  assert.ok(!drafting.includes("draft-design"));
  assert.ok(startersFor(null, ["artifact_save"]).some((s) => s.id === "draft-design"));

  // Without Jira, no Jira starter; the rest stay.
  const noJira = startersFor("payments", ALL.filter((t) => !t.startsWith("jira_"))).map((s) => s.id);
  assert.ok(!noJira.includes("design-from-jira"));
  assert.ok(noJira.includes("request-implementation"));
  assert.ok(!startersFor(null, ALL.filter((t) => t !== "jira_search")).some((s) => s.id === "search-jira"));
});

test("a selected suggestion cannot produce a sendable message without user context", () => {
  const starter = startersFor("payments", ALL)[0];
  assert.equal(buildStarterMessage(starter, ""), "");
  assert.equal(buildStarterMessage(starter, "   \n\t  "), "");
  assert.equal(buildStarterMessage(null, "   "), "");
});

test("buildStarterMessage combines the selected suggestion with user context", () => {
  const starter = startersFor("payments", ALL).find((s) => s.id === "design-from-jira")!;
  assert.equal(
    buildStarterMessage(starter, "  PAY-142 focusing on idempotent retries  "),
    "Draft a design from a Jira feature of payments.\n\nPAY-142 focusing on idempotent retries",
  );
  assert.equal(buildStarterMessage(null, "  Plain question  "), "Plain question");
});
