import assert from "node:assert/strict";
import { test } from "node:test";

import { buildStarterMessage, startersFor } from "../lib/starters.ts";

test("starter suggestions provide tailored context prompts and unique ids", () => {
  for (const team of [null, "payments"]) {
    const list = startersFor(team);
    assert.ok(list.length > 0 && list.length <= 10);
    const ids = new Set(list.map((s) => s.id));
    assert.equal(ids.size, list.length);
    for (const s of list) {
      assert.ok(s.title.trim().length > 0);
      assert.ok(s.prompt.trim().length > 0);
      assert.ok(s.contextPlaceholder.trim().length > 0);
      assert.ok(s.contextHint.trim().length > 0);
    }
  }
});

test("a selected suggestion cannot produce a sendable message without user context", () => {
  const starter = startersFor("payments")[0];
  assert.equal(buildStarterMessage(starter, ""), "");
  assert.equal(buildStarterMessage(starter, "   \n\t  "), "");
  assert.equal(buildStarterMessage(null, "   "), "");
});

test("buildStarterMessage combines the selected suggestion with user context", () => {
  const starter = startersFor("payments").find((s) => s.id === "design-from-jira")!;
  assert.equal(
    buildStarterMessage(starter, "  PAY-142 focusing on idempotent retries  "),
    "Draft a design from a Jira feature of payments.\n\nPAY-142 focusing on idempotent retries",
  );
  assert.equal(buildStarterMessage(null, "  Plain question  "), "Plain question");
});
