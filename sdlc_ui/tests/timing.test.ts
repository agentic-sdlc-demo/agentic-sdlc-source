import assert from "node:assert/strict";
import { test } from "node:test";

import { RunClock, seconds, turnMarks } from "../lib/timing.ts";

test("turn marks: each turn's first and last assistant message, and the latest turn's first", () => {
  const marks = turnMarks([
    { id: "u1", role: "user" },
    { id: "a1", role: "assistant" },
    { id: "a2", role: "assistant" },
    { id: "u2", role: "user" },
    { id: "a3", role: "assistant" },
  ]);
  assert.deepEqual([...marks.firstOfTurn], ["a1", "a3"]);
  assert.deepEqual([...marks.last], ["a2", "a3"]);
  assert.equal(marks.latestFirst, "a3");
  // Only older turns answered so far: nothing in the latest turn may say it is working.
  assert.equal(turnMarks([{ id: "u1", role: "user" }, { id: "a1", role: "assistant" }, { id: "u2", role: "user" }]).latestFirst, null);
});

test("messages of a turn show their time after the user's message, the last one the total", () => {
  const clock = new RunClock();
  clock.observe(["old"], false, 0); // history: not timed
  clock.observe(["old", "u1"], true, 1_000); // the user sends; the run starts
  clock.observe(["old", "u1", "a1"], true, 3_400);
  clock.observe(["old", "u1", "a1", "a2"], true, 9_000);
  clock.observe(["old", "u1", "a1", "a2"], false, 10_800); // the run ends
  assert.equal(clock.label("old", true), "");
  assert.equal(clock.label("a1", false), "+2.4 s");
  assert.equal(clock.label("a2", true), "+8.0 s · total 9.8 s");
});

test("seconds read naturally", () => {
  assert.equal(seconds(950), "0.9 s");
  assert.equal(seconds(12_400), "12 s");
  assert.equal(seconds(125_000), "2 min 5 s");
});
