"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import {
  BoltIcon,
  ChatIcon,
  CheckIcon,
  ChevronDownIcon,
  CommentIcon,
  DocumentIcon,
  DotsIcon,
  ExternalAiIcon,
  LinkIcon,
  MenuIcon,
  PlusIcon,
  SearchIcon,
  ShieldIcon,
  StarIcon,
  TerminalIcon,
  TrashIcon,
  UserIcon,
  UsersIcon,
} from "@/components/Icons";
import { FloatingNotifications } from "@/components/FloatingNotifications";
import { formatTeamLabel, useWorkspace } from "@/components/WorkspaceContext";
import { type AttachedArtifact, artifactKey } from "@/lib/artifactComments";
import { type Chat, describeExternalSurface, type ExternalSurfaceInfo, formatWhen } from "@/lib/client";

const SIGN_OUT = "/_gcp_iap/clear_login_cookie";

function formatSessionDate(iso: string): string {
  if (!iso) return "";
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) return "";
  const now = new Date();
  if (when.toDateString() === now.toDateString()) return "Today";
  return formatWhen(iso, now);
}

function ExternalSurfaceBadge({ surface }: { surface: ExternalSurfaceInfo }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [tooltip, setTooltip] = useState<{ top: number; left: number; below: boolean } | null>(null);

  const show = () => {
    const rect = ref.current?.getBoundingClientRect();
    if (!rect) return;
    const width = 224;
    const below = rect.top < 84;
    const left = Math.min(
      Math.max(12, rect.left + rect.width / 2 - width / 2),
      window.innerWidth - width - 12,
    );
    setTooltip({ top: below ? rect.bottom + 8 : rect.top - 8, left, below });
  };

  const hide = () => setTooltip(null);

  useEffect(() => {
    if (!tooltip) return;
    window.addEventListener("scroll", hide, true);
    return () => window.removeEventListener("scroll", hide, true);
  }, [tooltip]);

  return (
    <span
      ref={ref}
      className="session-external-badge"
      aria-label={`${surface.tooltipTitle}: ${surface.tooltipDetail}`}
      onMouseEnter={show}
      onMouseLeave={hide}
    >
      <ExternalAiIcon size={11} />
      {tooltip &&
        typeof document !== "undefined" &&
        createPortal(
          <span
            className={`session-external-tooltip ${tooltip.below ? "below" : ""}`}
            role="tooltip"
            style={{ top: `${tooltip.top}px`, left: `${tooltip.left}px` }}
          >
            <strong>{surface.tooltipTitle}</strong>
            <span>{surface.tooltipDetail}</span>
          </span>,
          document.body,
        )}
    </span>
  );
}

function SessionRow({
  chat,
  active,
  starred,
  onSelect,
  onToggleStar,
  onDelete,
  variant = "sidebar",
}: {
  chat: Chat;
  active: boolean;
  starred: boolean;
  onSelect: () => void;
  onToggleStar: () => void;
  onDelete?: () => void;
  variant?: "sidebar" | "modal";
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const dateStr = formatSessionDate(chat.updatedAt);
  const externalSurface = describeExternalSurface(chat.surface);

  return (
    <div className={`session-row ${variant === "modal" ? "session-row-modal" : ""} ${active ? "active" : ""}`}>
      <button type="button" className="session-main" onClick={onSelect}>
        <span className="session-title" title={chat.title}>
          {chat.title}
        </span>
        <span className="session-meta">
          {externalSurface && <ExternalSurfaceBadge surface={externalSurface} />}
          {chat.team ? (
            <>
              <span className={`session-team ${starred || active ? "accent" : ""}`}>
                <UsersIcon size={12} />
                {formatTeamLabel(chat.team)}
              </span>
              {dateStr && <span className="session-sep">· {dateStr}</span>}
            </>
          ) : (
            <span className="session-personal">
              {dateStr ? `${dateStr} · ` : ""}
              {externalSurface ? externalSurface.label : "Personal"}
            </span>
          )}
        </span>
      </button>

      <div className="session-actions">
        {variant === "sidebar" && onDelete && (
          <div className="session-menu-wrap">
            <button
              type="button"
              className="session-icon-btn session-more-btn"
              aria-label={`Session options for ${chat.title}`}
              onClick={(e) => {
                e.stopPropagation();
                setMenuOpen((v) => !v);
              }}
            >
              <DotsIcon size={14} />
            </button>
            {menuOpen && (
              <div className="session-popover" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  className="danger"
                  onClick={(e) => {
                    e.stopPropagation();
                    setMenuOpen(false);
                    onDelete();
                  }}
                >
                  <TrashIcon size={13} />
                  Delete session
                </button>
              </div>
            )}
          </div>
        )}
        <button
          type="button"
          className={`session-icon-btn session-star-btn ${starred ? "starred" : ""}`}
          aria-label={starred ? `Unstar ${chat.title}` : `Star ${chat.title}`}
          title={starred ? "Pinned to top" : "Pin to top"}
          onClick={(e) => {
            e.stopPropagation();
            onToggleStar();
          }}
        >
          <StarIcon size={15} filled={starred} />
        </button>
      </div>
    </div>
  );
}

function SearchSessionsModal() {
  const { searchOpen, setSearchOpen, chats, starredIds, toggleStar, activeChatId, selectChat } = useWorkspace();
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (searchOpen) {
      setQuery("");
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [searchOpen]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = q
      ? chats.filter(
          (c) =>
            c.title.toLowerCase().includes(q) ||
            (c.team ?? "personal").toLowerCase().includes(q) ||
            (describeExternalSurface(c.surface)?.label.toLowerCase().includes(q) ?? false),
        )
      : chats;
    return [...list].sort((a, b) => Number(starredIds.has(b.id)) - Number(starredIds.has(a.id)));
  }, [chats, query, starredIds]);

  if (!searchOpen) return null;

  return (
    <div className="modal-backdrop" role="presentation" onClick={() => setSearchOpen(false)}>
      <div
        className="modal-card modal-search"
        role="dialog"
        aria-modal="true"
        aria-labelledby="search-sessions-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h2 id="search-sessions-title">Search sessions</h2>
          <button type="button" className="modal-close" onClick={() => setSearchOpen(false)}>
            Close
          </button>
        </div>
        <div className="modal-search-box">
          <SearchIcon size={15} />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump back into a conversation"
            aria-label="Filter conversations"
          />
        </div>
        <div className="modal-list">
          {filtered.length ? (
            filtered.map((c) => (
              <SessionRow
                key={c.id}
                chat={c}
                variant="modal"
                active={c.id === activeChatId}
                starred={starredIds.has(c.id)}
                onSelect={() => {
                  selectChat(c.id);
                  setSearchOpen(false);
                }}
                onToggleStar={() => toggleStar(c.id)}
              />
            ))
          ) : (
            <p className="modal-empty">No conversations found.</p>
          )}
        </div>
      </div>
    </div>
  );
}

function ChooseTeamModal() {
  const { teamModalOpen, setTeamModalOpen, teams, selectedTeam, setSelectedTeam } = useWorkspace();

  if (!teamModalOpen) return null;

  const choose = (team: string | null) => {
    setSelectedTeam(team);
    setTeamModalOpen(false);
  };

  return (
    <div className="modal-backdrop modal-backdrop-soft" role="presentation" onClick={() => setTeamModalOpen(false)}>
      <div
        className="modal-card modal-team"
        role="dialog"
        aria-modal="true"
        aria-labelledby="choose-team-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h2 id="choose-team-title">Choose a team</h2>
          <button type="button" className="modal-close" onClick={() => setTeamModalOpen(false)}>
            Close
          </button>
        </div>
        <p className="modal-subtitle">Use your team&apos;s knowledge and tools.</p>

        <div className="team-option-list">
          <button
            type="button"
            className={`team-option ${selectedTeam === null ? "selected" : ""}`}
            onClick={() => choose(null)}
          >
            <span className="team-option-icon personal">
              <UserIcon size={15} />
            </span>
            <span className="team-option-body">
              <strong>No team</strong>
              <span>Continue without team context</span>
            </span>
            {selectedTeam === null && (
              <span className="team-option-check">
                <CheckIcon size={16} />
              </span>
            )}
          </button>

          {teams.map((team) => {
            const active = selectedTeam === team;
            return (
              <button
                type="button"
                key={team}
                className={`team-option ${active ? "selected" : ""}`}
                onClick={() => choose(team)}
              >
                <span className="team-option-icon">
                  <UsersIcon size={17} />
                </span>
                <span className="team-option-body">
                  <strong>{formatTeamLabel(team)}</strong>
                  <span>Team knowledge &amp; tools</span>
                </span>
                {active && (
                  <span className="team-option-check">
                    <CheckIcon size={16} />
                  </span>
                )}
              </button>
            );
          })}
        </div>

        <p className="modal-footnote">Only teams available in this workspace are shown.</p>
      </div>
    </div>
  );
}

function ArtifactPickerModal() {
  const {
    artifactModalOpen,
    setArtifactModalOpen,
    artifacts,
    artifactComments,
    attachedArtifact,
    setAttachedArtifact,
  } = useWorkspace();
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (artifactModalOpen) {
      setQuery("");
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [artifactModalOpen]);

  const commentCounts = useMemo(() => {
    const map = new Map<string, number>();
    for (const c of artifactComments) {
      map.set(c.artifactName, (map.get(c.artifactName) ?? 0) + 1);
    }
    return map;
  }, [artifactComments]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return artifacts;
    return artifacts.filter((a) => artifactKey(a).toLowerCase().includes(q));
  }, [artifacts, query]);

  // One artifact at a time, attached to the next message, before or during a session.
  if (!artifactModalOpen) return null;

  const choose = (artifact: AttachedArtifact | null) => {
    setAttachedArtifact(artifact);
    setArtifactModalOpen(false);
  };

  return (
    <div
      className="modal-backdrop modal-backdrop-soft"
      role="presentation"
      onClick={() => setArtifactModalOpen(false)}
    >
      <div
        className="modal-card modal-team"
        role="dialog"
        aria-modal="true"
        aria-labelledby="artifact-picker-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h2 id="artifact-picker-title">Attach artifact</h2>
          <button type="button" className="modal-close" onClick={() => setArtifactModalOpen(false)}>
            Close
          </button>
        </div>
        <p className="modal-subtitle">
          Select one document to attach to your next message. Its saved comments are attached with it.
        </p>

        {artifacts.length === 0 ? (
          <div className="comment-picker-empty">
            <DocumentIcon size={22} className="empty-icon" />
            <strong>No artifacts available</strong>
            <p>Artifacts saved during chats will appear here so you can attach them.</p>
            <Link
              href="/artifacts"
              className="btn-tinted btn-sm"
              onClick={() => setArtifactModalOpen(false)}
            >
              Open Artifacts
            </Link>
          </div>
        ) : (
          <>
            {artifacts.length > 4 && (
              <div className="modal-search-box">
                <SearchIcon size={15} />
                <input
                  ref={inputRef}
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Filter artifacts by name…"
                  aria-label="Filter artifacts"
                />
              </div>
            )}

            <div className="modal-list team-option-list">
              <button
                type="button"
                className={`team-option ${attachedArtifact === null ? "selected" : ""}`}
                onClick={() => choose(null)}
              >
                <span className="team-option-icon personal">
                  <DocumentIcon size={15} />
                </span>
                <span className="team-option-body">
                  <strong>No artifact</strong>
                  <span>Continue without attaching a document</span>
                </span>
                {attachedArtifact === null && (
                  <span className="team-option-check">
                    <CheckIcon size={16} />
                  </span>
                )}
              </button>

              {filtered.length === 0 ? (
                <p className="modal-empty">No matching artifacts.</p>
              ) : (
                filtered.map((artifact) => {
                  const key = artifactKey(artifact);
                  const active = attachedArtifact !== null && artifactKey(attachedArtifact) === key;
                  const cCount = commentCounts.get(key) ?? 0;
                  return (
                    <div key={key} className={`artifact-picker-row ${active ? "selected" : ""}`}>
                      <button
                        type="button"
                        className="artifact-picker-select"
                        onClick={() => choose(artifact.team ? { name: artifact.name, team: artifact.team } : { name: artifact.name })}
                      >
                        <span className="team-option-icon">
                          <DocumentIcon size={16} />
                        </span>
                        <span className="team-option-body">
                          <strong>
                            {artifact.name}
                            {artifact.team && <span className="team-badge">{artifact.team}</span>}
                          </strong>
                          <span>
                            {cCount > 0
                              ? `${cCount} ${cCount === 1 ? "comment" : "comments"} · included automatically`
                              : "No comments"}
                            {artifact.created_at ? ` · ${formatWhen(artifact.created_at)}` : ""}
                          </span>
                        </span>
                      </button>
                      <Link
                        href={`/artifacts?artifact=${encodeURIComponent(key)}&comments=1`}
                        className="artifact-picker-comments-btn"
                        onClick={() => setArtifactModalOpen(false)}
                        title={`Open ${artifact.name} comments`}
                        aria-label={`Open comments for ${artifact.name}`}
                      >
                        <CommentIcon size={13} />
                        <span>Comments</span>
                      </Link>
                      {active && (
                        <span className="team-option-check">
                          <CheckIcon size={16} />
                        </span>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </>
        )}

        <p className="modal-footnote">
          One artifact at a time. It is sent with your next message, in a new or a running session.
        </p>
      </div>
    </div>
  );
}

function AccountFooter() {
  const { me, teams, theme, toggleTheme } = useWorkspace();
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  const title = me?.email || "Workspace account";

  return (
    <div className="sidebar-account" ref={wrapRef}>
      {open && (
        <div className="account-popover" role="menu" aria-label="Workspace account menu">
          <div className="account-popover-id">
            <span className="account-avatar">
              <UserIcon size={15} />
            </span>
            <div className="account-meta">
              <span className="account-name" title={title}>
                {title}
              </span>
              <span className="account-sub">
                {teams.length ? teams.map(formatTeamLabel).join(" · ") : "Account settings"}
              </span>
            </div>
          </div>

          <div className="account-divider" />

          <button
            type="button"
            className="account-theme-row"
            role="switch"
            aria-checked={theme === "dark"}
            onClick={toggleTheme}
          >
            <span>Dark mode</span>
            <span className={`theme-switch ${theme === "dark" ? "on" : ""}`}>
              <span className="theme-switch-thumb" />
            </span>
          </button>

          <div className="account-divider" />

          <a className="account-signout" href={SIGN_OUT}>
            Sign out
          </a>
        </div>
      )}

      <button
        type="button"
        className="account-trigger"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="account-avatar">
          <UserIcon size={15} />
        </span>
        <span className="account-meta">
          <span className="account-name" title={title}>
            Workspace account
          </span>
          <span className="account-sub" title={me?.email}>
            {me?.email || "Account settings"}
          </span>
        </span>
        <span className={`account-chevron ${open ? "open" : ""}`}>
          <ChevronDownIcon size={14} />
        </span>
      </button>
    </div>
  );
}

export function WorkspaceShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const {
    eventsEnabled,
    chats,
    starredIds,
    toggleStar,
    activeChatId,
    activeChat,
    selectChat,
    selectedTeam,
    startNewChat,
    deleteChat,
    setSearchOpen,
    mobileSidebarOpen,
    setMobileSidebarOpen,
    notifications,
    dismissNotification,
  } = useWorkspace();

  const isChat = pathname === "/";
  const navItems = useMemo(() => {
    const base = [
      { href: "/", label: "Chat", icon: ChatIcon },
      { href: "/artifacts", label: "Artifacts", icon: DocumentIcon },
      { href: "/connections", label: "Connections", icon: LinkIcon },
    ];
    if (eventsEnabled) base.push({ href: "/events", label: "Events", icon: BoltIcon });
    return base;
  }, [eventsEnabled]);

  const starredChats = useMemo(() => chats.filter((c) => starredIds.has(c.id)), [chats, starredIds]);
  const recentChats = useMemo(() => chats.filter((c) => !starredIds.has(c.id)), [chats, starredIds]);

  const headerInfo = useMemo(() => {
    if (pathname === "/") {
      const team = activeChat?.team ?? selectedTeam;
      return {
        section: "Chat",
        title: activeChat?.title || "New conversation",
        team: team ?? null,
        badge: team ? "Team context enabled" : "Private workspace",
      };
    }
    if (pathname.startsWith("/artifacts")) {
      return { section: "Artifacts", title: "Artifacts", team: null, badge: "Private workspace" };
    }
    if (pathname.startsWith("/connections")) {
      const sub = pathname.replace(/^\/connections\/?/, "");
      return {
        section: "Connections",
        title: sub ? `Connect ${sub.replace(/_/g, " ")}` : "Connections",
        team: null,
        badge: "Private workspace",
      };
    }
    if (pathname.startsWith("/events")) {
      return { section: "Events", title: "Events", team: null, badge: "Private workspace" };
    }
    return { section: "Workspace", title: "Agentic SDLC", team: null, badge: "Private workspace" };
  }, [activeChat, pathname, selectedTeam]);

  return (
    <div className="app-shell">
      {mobileSidebarOpen && (
        <div
          className="sidebar-scrim"
          role="presentation"
          onClick={() => setMobileSidebarOpen(false)}
        />
      )}

      <aside className={`sidebar ${mobileSidebarOpen ? "open" : ""}`} aria-label="Workspace navigation">
        <div className="sidebar-top">
          <Link
            href="/"
            className="sidebar-brand"
            onClick={(e) => {
              e.preventDefault();
              startNewChat(null);
            }}
          >
            <span className="brand-mark">
              <TerminalIcon size={18} />
            </span>
            <span className="brand-copy">
              <strong>Agentic SDLC</strong>
            </span>
          </Link>

          <nav className="sidebar-nav">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`nav-item ${active ? "active" : ""}`}
                  onClick={() => setMobileSidebarOpen(false)}
                >
                  <Icon size={17} />
                  <span>{item.label}</span>
                  {active && <span className="nav-dot" aria-hidden="true" />}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="sidebar-divider" />

        {isChat ? (
          <div className="sidebar-sessions">
            <div className="session-controls">
              <button
                type="button"
                className="btn-primary btn-new-chat"
                onClick={() => startNewChat(null)}
              >
                <span className="btn-new-chat-left">
                  <PlusIcon size={15} />
                  <span>New chat</span>
                </span>
                <kbd>⌘ K</kbd>
              </button>
              <button
                type="button"
                className="btn-search-sessions"
                aria-label="Search sessions"
                title="Search sessions"
                onClick={() => setSearchOpen(true)}
              >
                <SearchIcon size={16} />
              </button>
            </div>

            <div className="sessions-scroll">
              {starredChats.length > 0 && (
                <div className="session-group">
                  <div className="session-group-head">
                    <span>STARRED</span>
                  </div>
                  {starredChats.map((c) => (
                    <SessionRow
                      key={c.id}
                      chat={c}
                      active={c.id === activeChatId}
                      starred
                      onSelect={() => selectChat(c.id)}
                      onToggleStar={() => toggleStar(c.id)}
                      onDelete={() => deleteChat(c.id)}
                    />
                  ))}
                </div>
              )}

              <div className="session-group">
                <div className="session-group-head">
                  <span>RECENT SESSIONS</span>
                </div>
                {recentChats.length > 0 ? (
                  recentChats.map((c) => (
                    <SessionRow
                      key={c.id}
                      chat={c}
                      active={c.id === activeChatId}
                      starred={false}
                      onSelect={() => selectChat(c.id)}
                      onToggleStar={() => toggleStar(c.id)}
                      onDelete={() => deleteChat(c.id)}
                    />
                  ))
                ) : (
                  <p className="sessions-empty">No recent sessions yet.</p>
                )}
              </div>
            </div>
          </div>
        ) : (
          <div className="sidebar-blurb">
            <strong>One connected workspace</strong>
            <p>Knowledge, deliverables, and tools. Ready when you are.</p>
          </div>
        )}

        <div className="sidebar-divider" />
        <AccountFooter />
      </aside>

      <div className="workspace-main">
        <header className="workspace-header">
          <div className="header-left">
            <button
              type="button"
              className="mobile-menu-btn"
              aria-label="Open navigation"
              onClick={() => setMobileSidebarOpen(true)}
            >
              <MenuIcon size={18} />
            </button>
            <div className="header-titles">
              <div className="header-title-row">
                <span className="header-page-title">{headerInfo.title}</span>
                {headerInfo.team && (
                  <span className="team-pill">
                    <UsersIcon size={12} />
                    {formatTeamLabel(headerInfo.team)}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="header-right">
            <span className="workspace-status">
              <ShieldIcon size={15} />
              <span>{headerInfo.badge}</span>
            </span>
          </div>
        </header>

        <div className="workspace-body">{children}</div>
      </div>

      <SearchSessionsModal />
      <ChooseTeamModal />
      <ArtifactPickerModal />
      <FloatingNotifications notifications={notifications} onDismiss={dismissNotification} />
    </div>
  );
}
