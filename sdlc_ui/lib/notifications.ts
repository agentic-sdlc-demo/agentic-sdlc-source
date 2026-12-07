// Floating notifications: what an error says, and the stack of notifications shown at the top right. No React here,
// so the logic is tested directly with Node (explicit .ts imports for --experimental-strip-types).

import { ApiError, NetworkError } from "./client.ts";

export type NotificationVariant = "error";

export type FloatingNotification = {
  id: string;
  variant: NotificationVariant;
  title: string;
  message: string;
  /** Notifications with the same key replace each other; a persistent one is cleared by its key. */
  dedupeKey?: string;
  /** Milliseconds before it dismisses itself; 0 or less stays until dismissed or cleared. */
  durationMs: number;
};

export type NotificationInput = Omit<FloatingNotification, "id">;

export type ErrorNotificationOptions = {
  title?: string;
  message?: string;
  dedupeKey?: string;
  durationMs?: number;
  /** The browser reports it is offline (navigator.onLine === false). */
  offline?: boolean;
};

export const MAX_NOTIFICATIONS = 4;
export const DEFAULT_NOTIFICATION_DURATION_MS = 6000;
export const NETWORK_ERROR_KEY = "network-error";
export const NETWORK_ERROR_TITLE = "Network error";
export const NETWORK_ERROR_MESSAGE = "Check your connection and try again.";

const NETWORK_PATTERN =
  /failed to fetch|network\s?error|load failed|fetch failed|network request failed|internet disconnected|err_network|econnrefused/i;
const FALLBACK_MESSAGE = "Please try again.";

/** Whether an error means the BFF could not be reached, rather than that it answered with an error. */
export function isNetworkError(error: unknown, offline = false): boolean {
  if (offline) return true;
  if (error instanceof NetworkError) return true;
  if (error instanceof ApiError) return false;
  if (error instanceof Error) return error.name === "NetworkError" || NETWORK_PATTERN.test(error.message);
  if (typeof error === "string") return NETWORK_PATTERN.test(error);
  return false;
}

function statusTitle(status: number): string {
  if (status === 401) return "Sign-in required";
  if (status === 403) return "Access denied";
  if (status === 404) return "Not found";
  if (status === 400 || status === 422) return "Invalid request";
  if (status === 408 || status === 504) return "Request timed out";
  if (status === 429) return "Too many requests";
  if (status === 502 || status === 503) return "Service unavailable";
  if (status >= 500) return "Server error";
  return "Request failed";
}

function normalized(text: unknown): string {
  return typeof text === "string" ? text.replace(/\s+/g, " ").trim() : "";
}

function messageOf(error: unknown): string {
  if (error instanceof Error) return normalized(error.message);
  if (typeof error === "string") return normalized(error);
  return "";
}

function distinct(input: NotificationInput): NotificationInput {
  if (input.message.toLowerCase() === input.title.toLowerCase()) return { ...input, message: FALLBACK_MESSAGE };
  return input;
}

/** The notification for an error: network failures coalesce into one persistent notification. */
export function formatErrorNotification(error: unknown, options: ErrorNotificationOptions = {}): NotificationInput {
  if (isNetworkError(error, options.offline === true)) {
    return {
      variant: "error",
      title: NETWORK_ERROR_TITLE,
      message: NETWORK_ERROR_MESSAGE,
      dedupeKey: NETWORK_ERROR_KEY,
      durationMs: options.durationMs ?? 0,
    };
  }
  const message = messageOf(error) || normalized(options.message) || FALLBACK_MESSAGE;
  const durationMs = options.durationMs ?? DEFAULT_NOTIFICATION_DURATION_MS;
  const dedupeKey = options.dedupeKey;
  let title: string;
  if (options.title) title = options.title;
  else if (error instanceof ApiError) title = statusTitle(error.status);
  else title = /^something went wrong/i.test(message) ? "Request failed" : "Something went wrong";
  return distinct({ variant: "error", title, message, durationMs, ...(dedupeKey ? { dedupeKey } : {}) });
}

function sameNotification(a: Pick<FloatingNotification, "dedupeKey" | "title" | "message">, b: NotificationInput) {
  if (b.dedupeKey) return a.dedupeKey === b.dedupeKey;
  return !a.dedupeKey && a.title === b.title && a.message === b.message;
}

/** The stack with a new notification on top: an equal one is replaced, and the stack holds at most `max`. */
export function pushNotification(
  list: readonly FloatingNotification[],
  input: NotificationInput,
  id: string,
  max = MAX_NOTIFICATIONS,
): FloatingNotification[] {
  const kept = list.filter((n) => !sameNotification(n, input));
  return [{ ...input, id }, ...kept].slice(0, Math.max(1, max));
}

export function dismissNotificationById(list: readonly FloatingNotification[], id: string): FloatingNotification[] {
  return list.filter((n) => n.id !== id);
}

export function dismissNotificationsByKey(
  list: readonly FloatingNotification[],
  dedupeKey: string,
): FloatingNotification[] {
  return list.filter((n) => n.dedupeKey !== dedupeKey);
}
