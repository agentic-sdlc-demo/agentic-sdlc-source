// Browser-side calls to this origin's BFF. No secrets here: the server verifies the user on every request.

export type Chat = { id: string; title: string; updatedAt: string; team?: string; surface?: string };

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...init,
    cache: "no-store",
    headers: { "x-sdlc-request": "1", ...(init.body ? { "content-type": "application/json" } : {}), ...init.headers },
  });
  if (response.status === 204) return undefined as T;
  const body = (await response.json().catch(() => ({}))) as { message?: string };
  if (!response.ok) throw new ApiError(response.status, body.message ?? `HTTP ${response.status}`);
  return body as T;
}

/** "14:05" today, "3 Nov" this year, "3 Nov 2025" before. */
export function formatWhen(iso: string, now: Date = new Date()): string {
  const when = new Date(iso);
  if (!iso || Number.isNaN(when.getTime())) return "";
  if (when.toDateString() === now.toDateString()) {
    return when.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  }
  const sameYear = when.getFullYear() === now.getFullYear();
  return when.toLocaleDateString(undefined, { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) });
}

/** The messages a run sends: from the last user message on (the runtime session holds the rest). */
export function latestTurn<T extends { role?: string }>(messages: T[]): T[] {
  for (let i = messages.length - 1; i >= 0; i--) if (messages[i].role === "user") return messages.slice(i);
  return messages;
}

/** Browser storage key for a user's starred sessions, scoped by their Subject ID (IAP sub / user_id). */
export function starredStorageKey(userId: string | null | undefined): string | null {
  const id = userId?.trim();
  return id ? `sdlc_starred_chats:${id}` : null;
}

const EXTERNAL_SURFACE_NAMES: Record<string, string> = {
  gemini_enterprise: "Gemini Enterprise",
  copilot_studio: "Copilot",
  microsoft_copilot: "Microsoft Copilot",
};

export type ExternalSurfaceInfo = {
  id: string;
  label: string;
  tooltipTitle: string;
  tooltipDetail: string;
};

/** Describe an external AI assistant (e.g. Gemini Enterprise, Copilot) when a session started outside sdlc_ui. */
export function describeExternalSurface(surface?: string | null): ExternalSurfaceInfo | null {
  const id = surface?.trim();
  if (!id || id === "sdlc_ui") return null;
  const label =
    EXTERNAL_SURFACE_NAMES[id] ??
    id
      .replace(/[_-]+/g, " ")
      .replace(/\b\w/g, (ch) => ch.toUpperCase());
  return {
    id,
    label,
    tooltipTitle: "External AI assistant",
    tooltipDetail: `Started in ${label}. You can view and continue this session here.`,
  };
}
