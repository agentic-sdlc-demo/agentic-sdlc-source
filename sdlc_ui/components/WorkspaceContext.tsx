"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

import {
  type ArtifactComment,
  type ArtifactSummary,
  type AttachedArtifact,
  artifactKey,
  commentsStorageKey,
  parseStoredComments,
  updateCommentNote,
  withoutCommentsFor,
} from "@/lib/artifactComments";
import { api, type Chat, chatTitle, onApiReachable, starredStorageKey } from "@/lib/client";
import { type ConnectionListing, type ConnectionsSummary, summarizeConnections } from "@/lib/connections";
import {
  dismissNotificationById,
  dismissNotificationsByKey,
  type ErrorNotificationOptions,
  type FloatingNotification,
  formatErrorNotification,
  isNetworkError,
  NETWORK_ERROR_KEY,
  type NotificationInput,
  pushNotification,
} from "@/lib/notifications";

export type Me = {
  user_id?: string;
  email?: string;
  teams?: Record<string, string[]>;
  user_groups?: string[];
  access?: {
    tools?: string[];
    sources?: string[];
    tool_groups?: string[];
  };
};

export type Theme = "dark" | "light";

const CHAT_ID = /^[A-Za-z0-9_-]{1,128}$/;
const THEME_STORAGE = "sdlc_theme";

type WorkspaceContextValue = {
  me: Me | null;
  teams: string[];
  eventsEnabled: boolean;
  connectionsSummary: ConnectionsSummary | null;
  refreshConnections: () => void;
  theme: Theme;
  setTheme: (next: Theme) => void;
  toggleTheme: () => void;
  chats: Chat[];
  refreshChats: () => void;
  /** Floating notifications at the top right, newest first. */
  notifications: FloatingNotification[];
  notify: (input: NotificationInput) => string;
  notifyError: (error: unknown, options?: ErrorNotificationOptions) => string;
  dismissNotification: (id: string) => void;
  dismissNotificationByKey: (dedupeKey: string) => void;
  starredIds: Set<string>;
  toggleStar: (id: string) => void;
  artifacts: ArtifactSummary[];
  refreshArtifacts: () => void;
  artifactComments: ArtifactComment[];
  addArtifactComment: (input: Omit<ArtifactComment, "id" | "createdAt">) => ArtifactComment;
  updateArtifactComment: (id: string, note: string) => void;
  deleteArtifactComment: (id: string) => void;
  clearArtifactCommentsFor: (artifactName: string) => void;
  /** Clears an artifact's comments once a message carrying them has been sent. */
  clearSentArtifactComments: (artifactName: string) => void;
  attachedArtifact: AttachedArtifact | null;
  setAttachedArtifact: (artifact: AttachedArtifact | null) => void;
  clearAttachedArtifact: () => void;
  useArtifactInChat: (artifact: AttachedArtifact) => void;
  activeChatId: string | null;
  activeChat: Chat | null;
  selectChat: (id: string | null) => void;
  selectedTeam: string | null;
  /** The tools the user may use in the selected scope; null while unknown. Starters are filtered by them. */
  scopeTools: string[] | null;
  setSelectedTeam: (team: string | null) => void;
  startNewChat: (team?: string | null) => void;
  /** `title`: what the user typed, which names the chat (the prompt may carry a starter or an artifact first). */
  createAndSend: (
    prompt: string,
    teamOverride?: string | null,
    attachedArtifactName?: string | null,
    title?: string,
  ) => Promise<void>;
  pendingMessage: { chatId: string; text: string } | null;
  consumePendingMessage: (chatId: string) => string | null;
  deleteChat: (id: string) => Promise<void>;
  searchOpen: boolean;
  setSearchOpen: (open: boolean) => void;
  teamModalOpen: boolean;
  setTeamModalOpen: (open: boolean) => void;
  artifactModalOpen: boolean;
  setArtifactModalOpen: (open: boolean) => void;
  mobileSidebarOpen: boolean;
  setMobileSidebarOpen: (open: boolean) => void;
};

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function formatTeamLabel(team: string): string {
  if (!team) return "";
  return team.charAt(0).toUpperCase() + team.slice(1);
}

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();

  const [me, setMe] = useState<Me | null>(null);
  const [eventsEnabled, setEventsEnabled] = useState(false);
  const [connectionsSummary, setConnectionsSummary] = useState<ConnectionsSummary | null>(null);
  const [theme, setThemeState] = useState<Theme>("dark");
  const [chats, setChats] = useState<Chat[]>([]);
  const [notifications, setNotifications] = useState<FloatingNotification[]>([]);
  const [starredIds, setStarredIds] = useState<Set<string>>(() => new Set());
  const [artifacts, setArtifacts] = useState<ArtifactSummary[]>([]);
  const [artifactComments, setArtifactComments] = useState<ArtifactComment[]>([]);
  const [attachedArtifact, setAttachedArtifact] = useState<AttachedArtifact | null>(null);
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [selectedTeam, setSelectedTeamState] = useState<string | null>(null);
  const [pendingMessage, setPendingMessage] = useState<{ chatId: string; text: string } | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const [teamModalOpen, setTeamModalOpen] = useState(false);
  const [artifactModalOpen, setArtifactModalOpen] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  const applyTheme = useCallback((next: Theme) => {
    setThemeState(next);
    document.documentElement.classList.toggle("dark", next === "dark");
    document.documentElement.dataset.theme = next;
    try {
      window.localStorage.setItem(THEME_STORAGE, next);
    } catch {
      /* storage unavailable */
    }
  }, []);

  const notificationSeq = useRef(0);
  const notify = useCallback((input: NotificationInput): string => {
    notificationSeq.current += 1;
    const id = `n${Date.now().toString(36)}-${notificationSeq.current}`;
    setNotifications((prev) => pushNotification(prev, input, id));
    return id;
  }, []);

  const notifyError = useCallback(
    (error: unknown, options: ErrorNotificationOptions = {}): string => {
      const offline = typeof navigator !== "undefined" && navigator.onLine === false;
      return notify(formatErrorNotification(error, { ...options, offline: options.offline ?? offline }));
    },
    [notify],
  );

  const dismissNotification = useCallback((id: string) => {
    setNotifications((prev) => dismissNotificationById(prev, id));
  }, []);

  const dismissNotificationByKey = useCallback((dedupeKey: string) => {
    setNotifications((prev) => dismissNotificationsByKey(prev, dedupeKey));
  }, []);

  const toggleTheme = useCallback(() => {
    applyTheme(theme === "dark" ? "light" : "dark");
  }, [applyTheme, theme]);

  const starredKey = useMemo(() => starredStorageKey(me?.user_id), [me?.user_id]);
  const commentsKey = useMemo(() => commentsStorageKey(me?.user_id), [me?.user_id]);

  // Initialize theme from browser storage
  useEffect(() => {
    try {
      const savedTheme = window.localStorage.getItem(THEME_STORAGE);
      if (savedTheme === "dark" || savedTheme === "light") {
        setThemeState(savedTheme);
        document.documentElement.classList.toggle("dark", savedTheme === "dark");
        document.documentElement.dataset.theme = savedTheme;
      } else {
        const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
        const initial: Theme = prefersDark ? "dark" : "light";
        setThemeState(initial);
        document.documentElement.classList.toggle("dark", initial === "dark");
        document.documentElement.dataset.theme = initial;
      }
    } catch {
      /* ignore */
    }
  }, []);

  // Load starred sessions scoped to the signed-in user's Subject ID (IAP sub / user_id)
  useEffect(() => {
    if (!starredKey) {
      setStarredIds(new Set());
      return;
    }
    try {
      const savedStars = window.localStorage.getItem(starredKey);
      if (savedStars) {
        const parsed = JSON.parse(savedStars);
        if (Array.isArray(parsed)) {
          setStarredIds(new Set(parsed.filter((x): x is string => typeof x === "string")));
          return;
        }
      }
    } catch {
      /* ignore */
    }
    setStarredIds(new Set());
  }, [starredKey]);

  // Load artifact comments scoped to the signed-in user's Subject ID
  useEffect(() => {
    if (!commentsKey) {
      setArtifactComments([]);
      return;
    }
    try {
      setArtifactComments(parseStoredComments(window.localStorage.getItem(commentsKey)));
    } catch {
      setArtifactComments([]);
    }
  }, [commentsKey]);

  const persistComments = useCallback(
    (next: ArtifactComment[]) => {
      if (!commentsKey) return;
      try {
        window.localStorage.setItem(commentsKey, JSON.stringify(next));
      } catch {
        /* ignore */
      }
    },
    [commentsKey],
  );

  // Called once a new chat's first prompt, with the attached artifact's comments in it, has been built: the comments
  // now belong to that chat, so they are cleared from this browser.
  const clearSentArtifactComments = useCallback(
    (artifactName: string) => {
      setArtifactComments((prev) => {
        const next = withoutCommentsFor(prev, artifactName);
        if (next !== prev) persistComments(next);
        return next;
      });
    },
    [persistComments],
  );

  const addArtifactComment = useCallback(
    (input: Omit<ArtifactComment, "id" | "createdAt">): ArtifactComment => {
      const id =
        typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
          ? crypto.randomUUID()
          : `c_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
      const created: ArtifactComment = {
        ...input,
        id,
        createdAt: new Date().toISOString(),
      };
      setArtifactComments((prev) => {
        const next = [created, ...prev];
        persistComments(next);
        return next;
      });
      return created;
    },
    [persistComments],
  );

  const updateArtifactComment = useCallback(
    (id: string, note: string) => {
      setArtifactComments((prev) => {
        const next = updateCommentNote(prev, id, note);
        if (next === prev) return prev;
        persistComments(next);
        return next;
      });
    },
    [persistComments],
  );

  const deleteArtifactComment = useCallback(
    (id: string) => {
      setArtifactComments((prev) => {
        const next = prev.filter((c) => c.id !== id);
        persistComments(next);
        return next;
      });
    },
    [persistComments],
  );

  const refreshArtifacts = useCallback(() => {
    api<{ artifacts: ArtifactSummary[] }>("/api/artifacts").then(
      (r) => setArtifacts(Array.isArray(r.artifacts) ? r.artifacts : []),
      () => undefined,
    );
  }, []);

  const clearArtifactCommentsFor = useCallback(
    (artifactName: string) => {
      setArtifactComments((prev) => {
        const next = prev.filter((c) => c.artifactName !== artifactName);
        if (next.length === prev.length) return prev;
        persistComments(next);
        return next;
      });
      setAttachedArtifact((prev) => (prev && artifactKey(prev) === artifactName ? null : prev));
      refreshArtifacts();
    },
    [persistComments, refreshArtifacts],
  );

  const clearAttachedArtifact = useCallback(() => {
    setAttachedArtifact(null);
  }, []);

  // Load user identity + events availability
  useEffect(() => {
    api<Me>("/api/me").then(setMe, () => setMe(null));
    api<{ enabled: boolean }>("/api/events").then(
      (e) => setEventsEnabled(Boolean(e.enabled)),
      () => setEventsEnabled(false),
    );
  }, []);

  // Once the list has loaded, a failed refresh (they run every 15 s) keeps it and stays quiet; the next one retries.
  // Only a list that never loaded shows a persistent error, once until it loads. A network failure shows the one
  // network notification, once per outage.
  const chatsLoaded = useRef(false);
  const chatsLoadErrorShown = useRef(false);
  const chatsNetworkFailed = useRef(false);
  const refreshChats = useCallback(() => {
    api<{ chats: Chat[] }>("/api/chats").then(
      (r) => {
        chatsLoaded.current = true;
        chatsLoadErrorShown.current = false;
        chatsNetworkFailed.current = false;
        setChats(r.chats);
        dismissNotificationByKey("chats-load");
      },
      (e: unknown) => {
        const offline = typeof navigator !== "undefined" && navigator.onLine === false;
        if (isNetworkError(e, offline)) {
          if (!chatsNetworkFailed.current) {
            chatsNetworkFailed.current = true;
            notifyError(e);
          }
          return;
        }
        if (chatsLoaded.current) {
          console.warn("chat list refresh failed; keeping the last list:", e instanceof Error ? e.message : e);
        } else if (!chatsLoadErrorShown.current) {
          chatsLoadErrorShown.current = true;
          notifyError(e, { title: "Unable to load sessions", dedupeKey: "chats-load", durationMs: 0 });
        }
      },
    );
  }, [dismissNotificationByKey, notifyError]);

  // Connectivity: offline shows the one persistent network notification; back online, or any HTTP answer from the
  // BFF, clears it.
  useEffect(() => {
    const showOffline = () => notifyError(new Error("offline"), { offline: true });
    const recovered = () => {
      chatsNetworkFailed.current = false;
      dismissNotificationByKey(NETWORK_ERROR_KEY);
    };
    if (typeof navigator !== "undefined" && navigator.onLine === false) showOffline();
    window.addEventListener("offline", showOffline);
    window.addEventListener("online", recovered);
    const unsubscribe = onApiReachable(recovered);
    return () => {
      window.removeEventListener("offline", showOffline);
      window.removeEventListener("online", recovered);
      unsubscribe();
    };
  }, [dismissNotificationByKey, notifyError]);

  const refreshConnections = useCallback(() => {
    api<ConnectionListing>("/api/connections").then(
      (data) => setConnectionsSummary(summarizeConnections(data)),
      () => undefined,
    );
  }, []);

  // Refresh artifacts whenever the picker modal opens
  useEffect(() => {
    if (artifactModalOpen) refreshArtifacts();
  }, [artifactModalOpen, refreshArtifacts]);

  // Sync URL ?chat=<id> on "/" and poll titles
  useEffect(() => {
    refreshChats();
    if (pathname === "/") {
      refreshConnections();
      refreshArtifacts();
      const id = new URLSearchParams(window.location.search).get("chat");
      if (id && CHAT_ID.test(id)) setActiveChatId(id);
    }
    const timer = setInterval(refreshChats, 15_000);
    return () => clearInterval(timer);
  }, [pathname, refreshArtifacts, refreshChats, refreshConnections]);

  // Global keyboard shortcuts: Cmd/Ctrl+K -> New chat, Escape -> close modals
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(false);
        setTeamModalOpen(false);
        setArtifactModalOpen(false);
        setActiveChatId(null);
        setPendingMessage(null);
        if (pathname === "/") {
          window.history.replaceState(null, "", "/");
        } else {
          router.push("/");
        }
      } else if (e.key === "Escape") {
        setSearchOpen(false);
        setTeamModalOpen(false);
        setArtifactModalOpen(false);
        setMobileSidebarOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pathname, router]);

  const toggleStar = useCallback(
    (id: string) => {
      setStarredIds((prev) => {
        const next = new Set(prev);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        if (starredKey) {
          try {
            window.localStorage.setItem(starredKey, JSON.stringify([...next]));
          } catch {
            /* ignore */
          }
        }
        return next;
      });
    },
    [starredKey],
  );

  const selectChat = useCallback(
    (id: string | null) => {
      setActiveChatId(id);
      setAttachedArtifact(null);
      setArtifactModalOpen(false);
      setMobileSidebarOpen(false);
      if (id) {
        const found = chats.find((c) => c.id === id);
        if (found) setSelectedTeamState(found.team ?? null);
        if (pathname === "/") {
          window.history.replaceState(null, "", `/?chat=${encodeURIComponent(id)}`);
        } else {
          router.push(`/?chat=${encodeURIComponent(id)}`);
        }
      } else {
        if (pathname === "/") {
          window.history.replaceState(null, "", "/");
        } else {
          router.push("/");
        }
      }
    },
    [chats, pathname, router],
  );

  const startNewChat = useCallback(
    (team?: string | null) => {
      setActiveChatId(null);
      setPendingMessage(null);
      setAttachedArtifact(null);
      setMobileSidebarOpen(false);
      if (team !== undefined) setSelectedTeamState(team);
      if (pathname === "/") {
        window.history.replaceState(null, "", "/");
      } else {
        router.push("/");
      }
    },
    [pathname, router],
  );

  // Attach one artifact to the next message: of the open chat when there is one, else of a new chat.
  const useArtifactInChat = useCallback(
    (artifact: AttachedArtifact) => {
      setAttachedArtifact(artifact);
      setMobileSidebarOpen(false);
      const target = activeChatId ? `/?chat=${encodeURIComponent(activeChatId)}` : "/";
      if (pathname === "/") {
        window.history.replaceState(null, "", target);
      } else {
        router.push(target);
      }
    },
    [activeChatId, pathname, router],
  );

  const setSelectedTeam = useCallback(
    (team: string | null) => {
      setSelectedTeamState(team);
      // If viewing an existing chat with a different team scope, begin a fresh draft in the chosen scope
      if (activeChatId) {
        const current = chats.find((c) => c.id === activeChatId);
        if ((current?.team ?? null) !== team) {
          setActiveChatId(null);
          if (pathname === "/") window.history.replaceState(null, "", "/");
        }
      }
    },
    [activeChatId, chats, pathname],
  );

  const createAndSend = useCallback(
    async (prompt: string, teamOverride?: string | null, attachedArtifactName?: string | null, title?: string) => {
      const text = prompt.trim();
      if (!text) return;
      const team = teamOverride !== undefined ? teamOverride : selectedTeam;
      const chatName = chatTitle(title) ?? chatTitle(text) ?? text;
      try {
        const { id } = await api<{ id: string }>("/api/chats", {
          method: "POST",
          body: JSON.stringify({ ...(team ? { team } : {}), title: chatName }),
        });
        if (attachedArtifactName) clearSentArtifactComments(attachedArtifactName);
        setPendingMessage({ chatId: id, text });
        setActiveChatId(id);
        setChats((prev) => [
          {
            id,
            title: chatName,
            updatedAt: new Date().toISOString(),
            ...(team ? { team } : {}),
          },
          ...prev.filter((c) => c.id !== id),
        ]);
        if (pathname === "/") {
          window.history.replaceState(null, "", `/?chat=${encodeURIComponent(id)}`);
        } else {
          router.push(`/?chat=${encodeURIComponent(id)}`);
        }
        refreshChats();
      } catch (e) {
        notifyError(e, { title: "Unable to start chat" });
      }
    },
    [clearSentArtifactComments, notifyError, pathname, refreshChats, router, selectedTeam],
  );

  const consumePendingMessage = useCallback(
    (chatId: string) => {
      if (pendingMessage && pendingMessage.chatId === chatId) {
        const text = pendingMessage.text;
        setPendingMessage(null);
        return text;
      }
      return null;
    },
    [pendingMessage],
  );

  const deleteChat = useCallback(
    async (id: string) => {
      try {
        await api(`/api/chats/${encodeURIComponent(id)}`, { method: "DELETE" });
      } catch (e) {
        notifyError(e, { title: "Unable to delete chat" });
        return;
      }
      setChats((cs) => cs.filter((c) => c.id !== id));
      setStarredIds((prev) => {
        if (!prev.has(id)) return prev;
        const next = new Set(prev);
        next.delete(id);
        if (starredKey) {
          try {
            window.localStorage.setItem(starredKey, JSON.stringify([...next]));
          } catch {
            /* ignore */
          }
        }
        return next;
      });
      if (id === activeChatId) {
        setActiveChatId(null);
        if (pathname === "/") window.history.replaceState(null, "", "/");
      }
    },
    [activeChatId, notifyError, pathname, starredKey],
  );

  const teams = useMemo(() => Object.keys(me?.teams ?? {}), [me]);
  const activeChat = useMemo(() => chats.find((c) => c.id === activeChatId) ?? null, [chats, activeChatId]);

  // The tools the user may use in the current scope (an open chat's team, else the chosen team, else their own),
  // as user_agent_mcp works them out from configuration. Kept with the team they are for, so an answer for an
  // earlier scope is never used; unknown (loading or failed) is null, which offers no starters.
  const scopeTeam = activeChat ? (activeChat.team ?? null) : selectedTeam;
  const [scopeAccess, setScopeAccess] = useState<{ team: string | null; tools: string[] } | null>(null);
  useEffect(() => {
    let current = true;
    const query = scopeTeam ? `?team=${encodeURIComponent(scopeTeam)}` : "";
    api<Me>(`/api/me${query}`).then(
      (r) => current && setScopeAccess({ team: scopeTeam, tools: r.access?.tools ?? [] }),
      () => current && setScopeAccess(null),
    );
    return () => {
      current = false;
    };
  }, [scopeTeam]);
  const scopeTools = scopeAccess && scopeAccess.team === scopeTeam ? scopeAccess.tools : null;

  const value = useMemo<WorkspaceContextValue>(
    () => ({
      me,
      teams,
      eventsEnabled,
      connectionsSummary,
      refreshConnections,
      theme,
      setTheme: applyTheme,
      toggleTheme,
      chats,
      refreshChats,
      notifications,
      notify,
      notifyError,
      dismissNotification,
      dismissNotificationByKey,
      starredIds,
      toggleStar,
      artifacts,
      refreshArtifacts,
      artifactComments,
      addArtifactComment,
      updateArtifactComment,
      deleteArtifactComment,
      clearArtifactCommentsFor,
      clearSentArtifactComments,
      attachedArtifact,
      setAttachedArtifact,
      clearAttachedArtifact,
      useArtifactInChat,
      activeChatId,
      activeChat,
      selectChat,
      selectedTeam: scopeTeam,
      scopeTools,
      setSelectedTeam,
      startNewChat,
      createAndSend,
      pendingMessage,
      consumePendingMessage,
      deleteChat,
      searchOpen,
      setSearchOpen,
      teamModalOpen,
      setTeamModalOpen,
      artifactModalOpen,
      setArtifactModalOpen,
      mobileSidebarOpen,
      setMobileSidebarOpen,
    }),
    [
      me,
      teams,
      eventsEnabled,
      connectionsSummary,
      refreshConnections,
      theme,
      applyTheme,
      toggleTheme,
      chats,
      refreshChats,
      notifications,
      notify,
      notifyError,
      dismissNotification,
      dismissNotificationByKey,
      starredIds,
      toggleStar,
      artifacts,
      refreshArtifacts,
      artifactComments,
      addArtifactComment,
      updateArtifactComment,
      deleteArtifactComment,
      clearArtifactCommentsFor,
      clearSentArtifactComments,
      attachedArtifact,
      clearAttachedArtifact,
      useArtifactInChat,
      activeChatId,
      activeChat,
      selectChat,
      scopeTeam,
      scopeTools,
      setSelectedTeam,
      startNewChat,
      createAndSend,
      pendingMessage,
      consumePendingMessage,
      deleteChat,
      searchOpen,
      teamModalOpen,
      artifactModalOpen,
      mobileSidebarOpen,
    ],
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspace() {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return ctx;
}
