"use client";

import {
  type CopilotChatViewProps,
  CopilotChatMessageView,
} from "@copilotkit/react-core/v2";
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";

import {
  ArrowUpIcon,
  BoltIcon,
  BookIcon,
  CheckIcon,
  CloseIcon,
  CodeIcon,
  DocumentIcon,
  GitBranchIcon,
  GridIcon,
  PaperclipIcon,
  SearchIcon,
  ShieldIcon,
  SpinnerIcon,
  StopIcon,
  TerminalIcon,
  UsersIcon,
} from "@/components/Icons";
import { formatTeamLabel, useWorkspace } from "@/components/WorkspaceContext";
import {
  type AttachedArtifact,
  buildPromptMessage,
  commentsForArtifact,
} from "@/lib/artifactComments";
import {
  startersFor,
  type StarterIconName,
  type StarterSuggestion,
} from "@/lib/starters";

const STARTER_ICONS: Record<StarterIconName, typeof GridIcon> = {
  grid: GridIcon,
  document: DocumentIcon,
  code: CodeIcon,
  book: BookIcon,
  "git-branch": GitBranchIcon,
  shield: ShieldIcon,
  search: SearchIcon,
  bolt: BoltIcon,
};

function StarterIcon({ name, size = 15, className }: { name: StarterIconName; size?: number; className?: string }) {
  const Icon = STARTER_ICONS[name] ?? GridIcon;
  return <Icon size={size} className={className} />;
}

export function ChatComposer({
  value,
  onChange,
  onSend,
  onStop,
  isRunning = false,
  team,
  onOpenTeamPicker,
  selectedStarter = null,
  onClearStarter,
  attachedArtifact = null,
  attachedArtifactCommentCount = 0,
  onOpenArtifactPicker,
  artifactLockedName = null,
  footerRight,
}: {
  value: string;
  onChange: (next: string) => void;
  onSend: (text: string) => void;
  onStop?: () => void;
  isRunning?: boolean;
  team: string | null;
  onOpenTeamPicker?: () => void;
  selectedStarter?: StarterSuggestion | null;
  onClearStarter?: () => void;
  attachedArtifact?: AttachedArtifact | null;
  attachedArtifactCommentCount?: number;
  onOpenArtifactPicker?: () => void;
  artifactLockedName?: string | null;
  footerRight?: React.ReactNode;
}) {
  const areaRef = useRef<HTMLTextAreaElement>(null);
  const nudgeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [contextNudge, setContextNudge] = useState(false);
  const canSend = value.trim().length > 0 && !isRunning;

  useEffect(() => {
    const el = areaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value]);

  // Focus the input as soon as the user selects a suggestion so they can type context right away.
  useEffect(() => {
    if (selectedStarter) {
      setContextNudge(false);
      areaRef.current?.focus();
    }
  }, [selectedStarter?.id]);

  useEffect(() => {
    if (value.trim().length > 0) setContextNudge(false);
  }, [value]);

  useEffect(
    () => () => {
      if (nudgeTimerRef.current) clearTimeout(nudgeTimerRef.current);
    },
    [],
  );

  const nudgeForContext = () => {
    setContextNudge(false);
    requestAnimationFrame(() => setContextNudge(true));
    if (nudgeTimerRef.current) clearTimeout(nudgeTimerRef.current);
    nudgeTimerRef.current = setTimeout(() => setContextNudge(false), 1600);
    areaRef.current?.focus();
  };

  const submit = () => {
    const trimmed = value.trim();
    if (isRunning) return;
    if (!trimmed) {
      if (selectedStarter) nudgeForContext();
      return;
    }
    onChange("");
    onSend(trimmed);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    } else if (e.key === "Escape" && selectedStarter && !value) {
      onClearStarter?.();
    }
  };

  const compact = !onOpenTeamPicker;
  const hasAttachments = Boolean(selectedStarter);
  const artifactLocked = Boolean(artifactLockedName);

  const actions = (
    <div className="composer-right">
      {compact && onOpenArtifactPicker && (
        <button
          type="button"
          className={`composer-attach-btn ${attachedArtifact ? "selected" : ""}`}
          disabled={artifactLocked}
          onClick={onOpenArtifactPicker}
          aria-label={
            artifactLocked
              ? `Artifact already attached in this session (${artifactLockedName})`
              : "Attach artifact"
          }
          title={
            artifactLocked
              ? `Only one artifact per session (already attached: ${artifactLockedName})`
              : attachedArtifact
                ? `Attached: ${attachedArtifact.name}`
                : "Attach artifact"
          }
        >
          <PaperclipIcon size={15} />
          {attachedArtifact && <span className="composer-attach-count">1</span>}
        </button>
      )}
      {isRunning ? (
        <button
          type="button"
          className="composer-send-btn active"
          onClick={onStop}
          aria-label="Stop generation"
          title="Stop generation"
        >
          <StopIcon size={14} />
        </button>
      ) : (
        <button
          type="button"
          className={`composer-send-btn ${canSend ? "active" : ""}`}
          disabled={!canSend}
          onClick={submit}
          aria-label={selectedStarter && !canSend ? "Add context to send" : "Send message"}
          title={selectedStarter && !canSend ? "Add context before starting" : "Send message"}
        >
          <ArrowUpIcon size={16} />
        </button>
      )}
    </div>
  );

  const textarea = (
    <textarea
      ref={areaRef}
      className="composer-input"
      rows={compact ? 1 : 2}
      value={value}
      disabled={isRunning}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={onKeyDown}
      placeholder={
        isRunning
          ? "The agent is working on your request…"
          : selectedStarter
            ? selectedStarter.contextPlaceholder
            : "Ask about requirements, designs, decisions, or code…"
      }
      aria-label={selectedStarter ? `Context for ${selectedStarter.title}` : "Message Agentic"}
    />
  );

  return (
    <div className="composer-wrap">
      <div
        className={`composer-box ${compact ? "compact" : ""} ${team ? "team-active" : ""} ${hasAttachments ? "starter-active" : ""} ${isRunning ? "running" : ""}`}
      >
        {selectedStarter && (
          <div className="composer-selected-row">
            <span className="composer-starter-chip">
              <StarterIcon name={selectedStarter.icon} size={13} />
              <span>{selectedStarter.title}</span>
              {onClearStarter && (
                <button
                  type="button"
                  className="composer-starter-clear"
                  onClick={onClearStarter}
                  aria-label={`Remove ${selectedStarter.title}`}
                  title="Remove suggestion"
                >
                  <CloseIcon size={12} />
                </button>
              )}
            </span>
            <span
              className={`composer-context-prompt ${contextNudge ? "nudge" : ""}`}
              role="status"
            >
              {selectedStarter.contextHint}
            </span>
          </div>
        )}

        {compact ? (
          <div className="composer-compact-row">
            {textarea}
            {actions}
          </div>
        ) : (
          <>
            {textarea}
            <div className="composer-toolbar">
              <div className="composer-left">
                <button
                  type="button"
                  className={`team-picker-btn ${team ? "selected" : ""}`}
                  onClick={onOpenTeamPicker}
                >
                  <UsersIcon size={14} />
                  <span>{team ? formatTeamLabel(team) : "Choose a team"}</span>
                </button>

                {onOpenArtifactPicker && (
                  <button
                    type="button"
                    className={`team-picker-btn comment-picker-btn ${attachedArtifact ? "selected" : ""}`}
                    onClick={onOpenArtifactPicker}
                    title={
                      attachedArtifact
                        ? attachedArtifactCommentCount > 0
                          ? `${attachedArtifact.name} · ${attachedArtifactCommentCount} ${attachedArtifactCommentCount === 1 ? "comment" : "comments"} included`
                          : attachedArtifact.name
                        : "Attach one artifact (including its comments) to this session"
                    }
                  >
                    {attachedArtifact ? <DocumentIcon size={14} /> : <PaperclipIcon size={14} />}
                    <span>{attachedArtifact ? attachedArtifact.name : "Attach artifact"}</span>
                  </button>
                )}

                {team && <span className="composer-context-hint">Team knowledge &amp; tools</span>}
              </div>
              {actions}
            </div>
          </>
        )}
      </div>

      <div className="composer-footer">
        <span>AI can make mistakes. Review important information.</span>
        {footerRight !== undefined ? (
          footerRight
        ) : (
          <span className="composer-keys">↵ Send &nbsp;·&nbsp; ⇧ ↵ New line</span>
        )}
      </div>
    </div>
  );
}

export function ChatHero({
  team,
  starters: startersProp,
  selectedStarterId,
  onSelectStarter,
  composer,
}: {
  team: string | null;
  starters?: StarterSuggestion[];
  selectedStarterId: string | null;
  onSelectStarter: (starter: StarterSuggestion | null) => void;
  composer: React.ReactNode;
}) {
  const starters = startersProp ?? startersFor(team);
  const label = team ? formatTeamLabel(team) : "";

  return (
    <div className="chat-empty-shell">
      <div className="chat-hero">
        <div className="hero-emblem" aria-hidden="true">
          <TerminalIcon size={28} />
        </div>

        <p className="hero-eyebrow">
          {team ? `${label.toUpperCase()} TEAM WORKSPACE` : "AGENTIC AI FOR SDLC"}
        </p>

        <h1 className="hero-title">
          {team ? (
            <>
              Your team&apos;s context.
              <br />
              Your next great idea.
            </>
          ) : (
            <>
              From a question
              <br />
              to your next great idea.
            </>
          )}
        </h1>

        <p className="hero-subtitle">
          {team
            ? "Turn your team's knowledge into requirements, designs, and decisions."
            : "Explore your knowledge, connect the dots, and build with confidence."}
        </p>

        <p className="hero-grounding">
          {team ? <UsersIcon size={14} /> : <BookIcon size={14} />}
          <span>
            {team
              ? `Grounded in ${label} knowledge & tools`
              : "Answers grounded in your connected knowledge"}
          </span>
        </p>
      </div>

      <div className="hero-bottom">
        <div className="starter-section">
          <div className="starter-header">
            {team ? (
              <span className="starter-label team">
                <UsersIcon size={14} />
                Suggested for {label}
              </span>
            ) : (
              <span className="starter-label">A few ways to get started</span>
            )}
          </div>

          <div className="starter-chips" role="group" aria-label="Suggested prompts">
            {starters.map((item) => {
              const selected = item.id === selectedStarterId;
              return (
                <button
                  type="button"
                  key={item.id}
                  className={`starter-chip ${selected ? "selected" : ""}`}
                  aria-pressed={selected}
                  onClick={() => onSelectStarter(selected ? null : item)}
                >
                  <StarterIcon name={item.icon} size={14} className="starter-icon" />
                  <span className="starter-chip-title">{item.title}</span>
                  {selected && <CheckIcon size={13} className="starter-check" />}
                </button>
              );
            })}
          </div>
        </div>

        {composer}
      </div>
    </div>
  );
}

/** Custom CopilotChatView bridging CopilotKit v2's AG-UI runtime with the Figma chat layout. */
export function FigmaChatView(props: CopilotChatViewProps) {
  const {
    activeChatId,
    selectedTeam,
    artifactComments,
    attachedArtifact,
    clearAttachedArtifact,
    activeSessionArtifact,
    markSessionArtifactUsed,
    setArtifactModalOpen,
    pendingMessage,
    consumePendingMessage,
    refreshChats,
  } = useWorkspace();

  const [draft, setDraft] = useState("");
  const [selectedStarterId, setSelectedStarterId] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const dispatchedRef = useRef<string | null>(null);

  const chatId = activeChatId ?? "";
  const messages = props.messages ?? [];
  const isRunning = Boolean(props.isRunning);
  const isConnecting = Boolean(props.isConnecting);

  const starters = useMemo(() => startersFor(selectedTeam), [selectedTeam]);
  const selectedStarter = useMemo(
    () => starters.find((s) => s.id === selectedStarterId) ?? null,
    [starters, selectedStarterId],
  );
  const effectiveArtifact = activeSessionArtifact ? null : attachedArtifact;
  const attachedCommentCount = useMemo(
    () =>
      effectiveArtifact ? commentsForArtifact(artifactComments, effectiveArtifact.name).length : 0,
    [artifactComments, effectiveArtifact],
  );

  // Auto-submit the first prompt when a user starts typing from the hero screen
  useEffect(() => {
    if (!chatId || isConnecting || !props.onSubmitMessage) return;
    if (
      pendingMessage &&
      pendingMessage.chatId === chatId &&
      dispatchedRef.current !== `${chatId}:${pendingMessage.text}`
    ) {
      const text = consumePendingMessage(chatId);
      if (text) {
        dispatchedRef.current = `${chatId}:${text}`;
        props.onSubmitMessage(text);
        setTimeout(refreshChats, 1200);
      }
    }
  }, [chatId, consumePendingMessage, isConnecting, pendingMessage, props, refreshChats]);

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [messages.length, isRunning]);

  const handleSend = (text: string) => {
    const full = buildPromptMessage(selectedStarter, effectiveArtifact, artifactComments, text);
    if (!full) return;
    if (effectiveArtifact && chatId) {
      markSessionArtifactUsed(chatId, effectiveArtifact.name);
      clearAttachedArtifact();
    }
    setSelectedStarterId(null);
    props.onSubmitMessage?.(full);
    setTimeout(refreshChats, 1500);
  };

  // Once a session has started, its team scope is fixed; hide team selection from the composer.
  const composer = (
    <ChatComposer
      value={draft}
      onChange={setDraft}
      onSend={handleSend}
      onStop={props.onStop}
      isRunning={isRunning}
      team={selectedTeam}
      selectedStarter={selectedStarter}
      onClearStarter={() => setSelectedStarterId(null)}
      attachedArtifact={effectiveArtifact}
      attachedArtifactCommentCount={attachedCommentCount}
      onOpenArtifactPicker={() => setArtifactModalOpen(true)}
      artifactLockedName={activeSessionArtifact}
    />
  );

  if (
    !messages.length &&
    !isRunning &&
    !isConnecting &&
    !(pendingMessage && pendingMessage.chatId === chatId)
  ) {
    return (
      <ChatHero
        team={selectedTeam}
        starters={starters}
        selectedStarterId={selectedStarter?.id ?? null}
        onSelectStarter={(starter) => setSelectedStarterId(starter?.id ?? null)}
        composer={composer}
      />
    );
  }

  const MessageViewComponent =
    typeof props.messageView === "function" ? props.messageView : CopilotChatMessageView;

  const lastMsg = messages[messages.length - 1];
  const waitingForFirstChunk = isRunning && (!lastMsg || lastMsg.role === "user");

  return (
    <div className="chat-active-shell">
      <div className="chat-messages-scroll" ref={scrollRef}>
        <div className="chat-messages-inner">
          <MessageViewComponent messages={messages} isRunning={isRunning} />

          {waitingForFirstChunk && (
            <div className="agent-working-turn">
              <div className="assistant-head">
                <span className="assistant-avatar">
                  <TerminalIcon size={13} />
                </span>
                <strong>Agentic</strong>
                <span className="assistant-sub">
                  · {selectedTeam ? `Working with ${formatTeamLabel(selectedTeam)}` : "Thinking…"}
                </span>
              </div>
              <div className="working-card">
                <div className="working-card-head">
                  <div>
                    <h3>{selectedTeam ? "Gathering team context" : "Working on your request"}</h3>
                    <p>Checking your sources and tools…</p>
                  </div>
                  <span className="status-pill running">
                    <SpinnerIcon size={12} className="spin" />
                    In progress
                  </span>
                </div>
                <div className="working-active-row">
                  <span className="working-active-left">
                    <SpinnerIcon size={14} className="spin" />
                    <span>Preparing a response…</span>
                  </span>
                  <span className="working-now">Now</span>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="chat-composer-dock">{composer}</div>
    </div>
  );
}
