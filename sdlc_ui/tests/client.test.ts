import assert from "node:assert/strict";
import { test } from "node:test";

import { describeExternalSurface, starredStorageKey } from "../lib/client.ts";

test("starred sessions storage key is scoped by Subject ID", () => {
  assert.equal(starredStorageKey("1001"), "sdlc_starred_chats:1001");
  assert.equal(starredStorageKey("  sub-abc  "), "sdlc_starred_chats:sub-abc");
  assert.equal(starredStorageKey(""), null);
  assert.equal(starredStorageKey("   "), null);
  assert.equal(starredStorageKey(undefined), null);
  assert.equal(starredStorageKey(null), null);
});

test("describeExternalSurface detects external AI assistants and ignores native sdlc_ui sessions", () => {
  assert.equal(describeExternalSurface(undefined), null);
  assert.equal(describeExternalSurface(""), null);
  assert.equal(describeExternalSurface("sdlc_ui"), null);

  const gemini = describeExternalSurface("gemini_enterprise");
  assert.deepEqual(gemini, {
    id: "gemini_enterprise",
    label: "Gemini Enterprise",
    tooltipTitle: "External AI assistant",
    tooltipDetail: "Started in Gemini Enterprise. You can view and continue this session here.",
  });

  const copilot = describeExternalSurface("copilot_studio");
  assert.equal(copilot?.label, "Copilot");
  assert.equal(copilot?.tooltipTitle, "External AI assistant");

  const other = describeExternalSurface("custom_assistant");
  assert.equal(other?.label, "Custom Assistant");
  assert.match(other?.tooltipDetail ?? "", /Custom Assistant/);
});
