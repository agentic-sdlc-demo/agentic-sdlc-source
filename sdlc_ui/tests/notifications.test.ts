import assert from "node:assert/strict";
import { test } from "node:test";

import { ApiError, NetworkError } from "../lib/client.ts";
import {
  DEFAULT_NOTIFICATION_DURATION_MS,
  dismissNotificationById,
  dismissNotificationsByKey,
  type FloatingNotification,
  formatErrorNotification,
  isNetworkError,
  MAX_NOTIFICATIONS,
  NETWORK_ERROR_KEY,
  NETWORK_ERROR_MESSAGE,
  NETWORK_ERROR_TITLE,
  type NotificationInput,
  pushNotification,
} from "../lib/notifications.ts";

const input = (title: string, message: string, dedupeKey?: string): NotificationInput => ({
  variant: "error",
  title,
  message,
  durationMs: DEFAULT_NOTIFICATION_DURATION_MS,
  ...(dedupeKey ? { dedupeKey } : {}),
});

test("isNetworkError detects unreachable requests and the offline flag", () => {
  assert.equal(isNetworkError(new NetworkError()), true);
  assert.equal(isNetworkError(new TypeError("Failed to fetch")), true);
  assert.equal(isNetworkError(new TypeError("Load failed")), true);
  assert.equal(isNetworkError(new TypeError("NetworkError when attempting to fetch resource.")), true);
  assert.equal(isNetworkError("net::ERR_NETWORK_CHANGED"), true);
  const named = new Error("whatever");
  named.name = "NetworkError";
  assert.equal(isNetworkError(named), true);
  assert.equal(isNetworkError(new Error("Something broke")), false);
  assert.equal(isNetworkError(undefined), false);
  assert.equal(isNetworkError(new Error("Something broke"), true), true);
});

test("isNetworkError excludes an HTTP answer unless the browser is offline", () => {
  const answered = new ApiError(502, "Failed to fetch from the agent");
  assert.equal(isNetworkError(answered), false);
  assert.equal(isNetworkError(answered, true), true);
});

test("network errors coalesce into one persistent notification", () => {
  const expected = {
    variant: "error",
    title: NETWORK_ERROR_TITLE,
    message: NETWORK_ERROR_MESSAGE,
    dedupeKey: NETWORK_ERROR_KEY,
    durationMs: 0,
  };
  assert.deepEqual(formatErrorNotification(new NetworkError()), expected);
  assert.deepEqual(formatErrorNotification(new TypeError("Failed to fetch"), { title: "Unable to delete chat" }), expected);
  assert.deepEqual(formatErrorNotification(new ApiError(500, "boom"), { offline: true }), expected);
  assert.equal(formatErrorNotification(new NetworkError(), { durationMs: 3000 }).durationMs, 3000);
});

test("HTTP statuses map to titles, and a given title wins", () => {
  const cases: [number, string][] = [
    [401, "Sign-in required"],
    [403, "Access denied"],
    [404, "Not found"],
    [400, "Invalid request"],
    [422, "Invalid request"],
    [408, "Request timed out"],
    [504, "Request timed out"],
    [429, "Too many requests"],
    [502, "Service unavailable"],
    [503, "Service unavailable"],
    [500, "Server error"],
    [418, "Request failed"],
  ];
  for (const [status, title] of cases) {
    const n = formatErrorNotification(new ApiError(status, "The agent said no"));
    assert.equal(n.title, title, String(status));
    assert.equal(n.message, "The agent said no");
    assert.equal(n.durationMs, DEFAULT_NOTIFICATION_DURATION_MS);
    assert.equal(n.dedupeKey, undefined);
  }
  const custom = formatErrorNotification(new ApiError(404, "no such chat"), {
    title: "Unable to delete chat",
    dedupeKey: "chat-delete",
    durationMs: 0,
  });
  assert.deepEqual(custom, {
    variant: "error",
    title: "Unable to delete chat",
    message: "no such chat",
    dedupeKey: "chat-delete",
    durationMs: 0,
  });
});

test("other errors get a generic title and a normalized message", () => {
  const n = formatErrorNotification(new Error("  the   list\n broke  "));
  assert.equal(n.title, "Something went wrong");
  assert.equal(n.message, "the list broke");
  assert.equal(formatErrorNotification(new Error("Something went wrong: x")).title, "Request failed");
  assert.equal(formatErrorNotification({}).message, "Please try again.");
  assert.equal(formatErrorNotification({}, { message: "Could not load." }).message, "Could not load.");
});

test("a message equal to its title is replaced", () => {
  // "Something went wrong…" is titled "Request failed", so the message differs from the title and stays.
  assert.equal(formatErrorNotification(new Error("Something went wrong")).message, "Something went wrong");
  assert.equal(formatErrorNotification(new Error("request failed"), { title: "Request failed" }).message, "Please try again.");
  assert.equal(formatErrorNotification(new ApiError(404, "not found")).message, "Please try again.");
  assert.equal(formatErrorNotification(new Error("unable to save"), { title: "Unable to save" }).message, "Please try again.");
});

test("pushNotification puts the newest first and replaces equal notifications", () => {
  let list: FloatingNotification[] = [];
  list = pushNotification(list, input("A", "one"), "1");
  list = pushNotification(list, input("B", "two"), "2");
  assert.deepEqual(
    list.map((n) => n.id),
    ["2", "1"],
  );
  list = pushNotification(list, input("A", "one"), "3"); // same title and message, no key
  assert.deepEqual(
    list.map((n) => n.id),
    ["3", "2"],
  );
  list = pushNotification(list, input("Load", "first", "artifacts-load"), "4");
  list = pushNotification(list, input("Load", "second", "artifacts-load"), "5"); // same key
  assert.deepEqual(
    list.map((n) => [n.id, n.message]),
    [
      ["5", "second"],
      ["3", "one"],
      ["2", "two"],
    ],
  );
  // A keyed notification does not replace an unkeyed one with the same text, nor the reverse.
  list = pushNotification(list, input("A", "one", "k"), "6");
  assert.equal(list.filter((n) => n.title === "A").length, 2);
});

test("pushNotification caps the stack", () => {
  let list: FloatingNotification[] = [];
  for (let i = 0; i < 6; i++) list = pushNotification(list, input(`T${i}`, "m"), String(i));
  assert.equal(list.length, MAX_NOTIFICATIONS);
  assert.deepEqual(
    list.map((n) => n.id),
    ["5", "4", "3", "2"],
  );
  assert.equal(pushNotification(list, input("X", "m"), "x", 2).length, 2);
  assert.equal(pushNotification(list, input("X", "m"), "x", 0).length, 1);
});

test("notifications are dismissed by id or by key", () => {
  let list: FloatingNotification[] = [];
  list = pushNotification(list, input("A", "one", NETWORK_ERROR_KEY), "1");
  list = pushNotification(list, input("B", "two"), "2");
  list = pushNotification(list, input("C", "three", "chats-load"), "3");
  assert.deepEqual(
    dismissNotificationById(list, "2").map((n) => n.id),
    ["3", "1"],
  );
  assert.deepEqual(
    dismissNotificationsByKey(list, NETWORK_ERROR_KEY).map((n) => n.id),
    ["3", "2"],
  );
  assert.equal(dismissNotificationById(list, "missing").length, 3);
});
