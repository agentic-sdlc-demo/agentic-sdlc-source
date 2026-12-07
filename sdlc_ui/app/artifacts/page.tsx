"use client";

import { useSearchParams } from "next/navigation";
import {
  type KeyboardEvent,
  type MouseEvent,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import Markdown from "react-markdown";

import {
  ArrowRightIcon,
  BookIcon,
  CheckIcon,
  CodeIcon,
  CommentIcon,
  DocumentIcon,
  EditIcon,
  PlusIcon,
  TrashIcon,
} from "@/components/Icons";
import { useWorkspace } from "@/components/WorkspaceContext";
import {
  type ArtifactComment,
  artifactKey,
  artifactPath,
  findCommentForLine,
  findLineRange,
  formatLineRange,
  type LineRange,
  parseArtifactKey,
  truncateExcerpt,
} from "@/lib/artifactComments";
import { api, formatWhen } from "@/lib/client";

// The latest version's metadata, and every version number
type Artifact = {
  name: string;
  version: number;
  created_at?: string;
  content_type?: string;
  size?: number;
  versions?: number[];
  team?: string; // a team artifact (DEC-0030)
  kind?: string;
  state?: string;
};
type Read = { name: string; version: number; content: string; content_type: string; team?: string };

const ALL = "";
const MINE = "/mine"; // not a team ID (those never start with "/")

type FloatingSelection = {
  quote: string;
  lineRange?: LineRange;
  top: number;
  left: number;
};

type CommentDraft = {
  quote: string;
  lineRange?: LineRange;
};

// The user's own artifacts (FR-ART-001, FR-ART-002) and the team artifacts of the user's teams (DEC-0030), read
// through user_agent_mcp as the signed-in user. `?artifact=<key>` opens one (its name, or `<team>/<name>`);
// `&comments=1` also opens its comments drawer. A team artifact cannot be deleted here.
export default function ArtifactsPage() {
  // useSearchParams needs a Suspense boundary for the static build.
  return (
    <Suspense fallback={null}>
      <ArtifactsPageContent />
    </Suspense>
  );
}

function ArtifactsPageContent() {
  const searchParams = useSearchParams();
  const requestedArtifact = searchParams.get("artifact");
  const requestedComments = searchParams.get("comments") === "1" || searchParams.get("comments") === "true";
  const {
    artifactComments,
    addArtifactComment,
    updateArtifactComment,
    deleteArtifactComment,
    clearArtifactCommentsFor,
    attachedArtifact,
    clearAttachedArtifact,
    useArtifactInChat,
    activeChatId,
    notifyError,
    dismissNotificationByKey,
  } = useWorkspace();

  const [items, setItems] = useState<Artifact[] | null>(null);
  const [scope, setScope] = useState<string>(ALL);
  const [open, setOpen] = useState<Read | null>(null);
  const openKey = open ? artifactKey(open) : null;
  const [loadFailed, setLoadFailed] = useState(false);
  const [viewMode, setViewMode] = useState<"preview" | "lines">("preview");
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [floatingSel, setFloatingSel] = useState<FloatingSelection | null>(null);
  const [draft, setDraft] = useState<CommentDraft | null>(null);
  const [noteText, setNoteText] = useState("");
  const [editingCommentId, setEditingCommentId] = useState<string | null>(null);
  const [editNoteText, setEditNoteText] = useState("");
  const [anchorLine, setAnchorLine] = useState<number | null>(null);
  const [focusedCommentId, setFocusedCommentId] = useState<string | null>(null);
  const [loadingArtifact, setLoadingArtifact] = useState<string | null>(requestedArtifact);
  // The artifact being shown or loaded, and the latest view request: a slower, older response is dropped.
  const activeArtifactRef = useRef<string | null>(null);
  const viewReqRef = useRef(0);

  const readerBodyRef = useRef<HTMLDivElement>(null);
  const docContentRef = useRef<HTMLDivElement>(null);
  const noteInputRef = useRef<HTMLTextAreaElement>(null);
  const editInputRef = useRef<HTMLTextAreaElement>(null);

  const refresh = useCallback(() => {
    api<{ artifacts: Artifact[] }>("/api/artifacts").then(
      (r) => {
        setItems(r.artifacts);
        setLoadFailed(false);
        dismissNotificationByKey("artifacts-load");
      },
      (e: unknown) => {
        setLoadFailed(true);
        notifyError(e, { title: "Unable to load artifacts", dedupeKey: "artifacts-load", durationMs: 0 });
      },
    );
  }, [dismissNotificationByKey, notifyError]);
  useEffect(refresh, [refresh]);
  useEffect(() => () => dismissNotificationByKey("artifacts-load"), [dismissNotificationByKey]);

  const teams = useMemo(
    () => [...new Set((items ?? []).flatMap((a) => (a.team ? [a.team] : [])))].sort(),
    [items],
  );
  const shown = useMemo(() => {
    if (!items || scope === ALL) return items;
    return items.filter((a) => (scope === MINE ? !a.team : a.team === scope));
  }, [items, scope]);

  const commentsByArtifact = useMemo(() => {
    const map = new Map<string, ArtifactComment[]>();
    for (const c of artifactComments) {
      const list = map.get(c.artifactName) ?? [];
      list.push(c);
      map.set(c.artifactName, list);
    }
    return map;
  }, [artifactComments]);
  const commentsByArtifactRef = useRef(commentsByArtifact);
  commentsByArtifactRef.current = commentsByArtifact;

  const openComments = useMemo(
    () => (openKey ? commentsByArtifact.get(openKey) ?? [] : []),
    [commentsByArtifact, openKey],
  );

  const commentedLines = useMemo(() => {
    const map = new Map<number, number>();
    for (const c of openComments) {
      if (!c.lineRange) continue;
      for (let ln = c.lineRange.start; ln <= c.lineRange.end; ln++) {
        map.set(ln, (map.get(ln) ?? 0) + 1);
      }
    }
    return map;
  }, [openComments]);

  const focusedRange = useMemo(() => {
    if (draft?.lineRange) return draft.lineRange;
    if (!focusedCommentId) return undefined;
    return openComments.find((c) => c.id === focusedCommentId)?.lineRange;
  }, [draft, focusedCommentId, openComments]);

  const rawLines = useMemo(() => (open ? open.content.replace(/\r\n/g, "\n").split("\n") : []), [open]);
  const isMarkdown = open?.content_type === "text/markdown";
  const effectiveMode: "preview" | "lines" = isMarkdown ? viewMode : "lines";

  const view = useCallback(async (key: string, options?: { openCommentsDrawer?: boolean; fromUrl?: boolean }) => {
    const reqId = ++viewReqRef.current;
    activeArtifactRef.current = key;
    setLoadingArtifact(key);
    try {
      const doc = await api<Read>(artifactPath(parseArtifactKey(key)));
      if (reqId !== viewReqRef.current) return;
      setOpen(doc);
      setLoadingArtifact(null);
      setViewMode(doc.content_type === "text/markdown" ? "preview" : "lines");
      setFloatingSel(null);
      setDraft(null);
      setNoteText("");
      setEditingCommentId(null);
      setEditNoteText("");
      setAnchorLine(null);
      setFocusedCommentId(null);
      setCommentsOpen(
        options?.openCommentsDrawer ?? (commentsByArtifactRef.current.get(artifactKey(doc))?.length ?? 0) > 0,
      );
      if (!options?.fromUrl) {
        window.history.replaceState(null, "", `/artifacts?artifact=${encodeURIComponent(artifactKey(doc))}`);
      }
    } catch (e) {
      if (reqId !== viewReqRef.current) return;
      activeArtifactRef.current = null;
      setLoadingArtifact(null);
      notifyError(e, { title: "Unable to open artifact" });
    }
  }, [notifyError]);

  // Open the artifact named in the URL (the artifact picker's Comments link, a shared link, back and forward).
  useEffect(() => {
    if (!requestedArtifact) return;
    if (activeArtifactRef.current === requestedArtifact) {
      if (requestedComments) setCommentsOpen(true);
      return;
    }
    void view(requestedArtifact, { openCommentsDrawer: requestedComments ? true : undefined, fromUrl: true });
  }, [requestedArtifact, requestedComments, view]);

  // The user's own artifacts only: a team artifact has no delete.
  const remove = async (name: string) => {
    if (!window.confirm(`Delete ${name}?`)) return;
    try {
      await api(`/api/artifacts/${encodeURIComponent(name)}`, { method: "DELETE" });
    } catch (e) {
      notifyError(e, { title: "Unable to delete artifact" });
      return;
    }
    clearArtifactCommentsFor(name);
    if (openKey === name || activeArtifactRef.current === name) {
      activeArtifactRef.current = null;
      setLoadingArtifact(null);
      window.history.replaceState(null, "", "/artifacts");
      setOpen(null);
      setDraft(null);
      setEditingCommentId(null);
      setEditNoteText("");
      setFloatingSel(null);
    }
    refresh();
  };

  // Focus the comment textarea whenever the user starts a comment draft
  useEffect(() => {
    if (draft) {
      setTimeout(() => noteInputRef.current?.focus(), 20);
    }
  }, [draft]);

  // Focus the edit textarea and place the caret at the end when editing a comment
  useEffect(() => {
    if (!editingCommentId) return;
    setTimeout(() => {
      const el = editInputRef.current;
      if (!el) return;
      el.closest(".comment-card")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      el.focus();
      el.setSelectionRange(el.value.length, el.value.length);
    }, 20);
  }, [editingCommentId]);

  // Clear floating selection button if the user clicks outside the document area
  useEffect(() => {
    if (!floatingSel) return;
    const onDown = (e: globalThis.MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (target?.closest(".selection-comment-fab")) return;
      if (!readerBodyRef.current?.contains(target)) setFloatingSel(null);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [floatingSel]);

  const inspectTextSelection = useCallback(() => {
    if (!open || !readerBodyRef.current || !docContentRef.current) {
      setFloatingSel(null);
      return;
    }
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
      setFloatingSel(null);
      return;
    }
    const range = sel.getRangeAt(0);
    if (!docContentRef.current.contains(range.commonAncestorContainer)) {
      setFloatingSel(null);
      return;
    }
    const quote = sel.toString().trim();
    if (!quote) {
      setFloatingSel(null);
      return;
    }
    const rect = range.getBoundingClientRect();
    const container = readerBodyRef.current;
    const containerRect = container.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) {
      setFloatingSel(null);
      return;
    }
    const top = Math.max(8, rect.top - containerRect.top + container.scrollTop - 40);
    const rawLeft = rect.left - containerRect.left + container.scrollLeft + rect.width / 2;
    const left = Math.min(Math.max(86, rawLeft), Math.max(86, container.clientWidth - 86));
    setFloatingSel({
      quote,
      lineRange: findLineRange(open.content, quote),
      top,
      left,
    });
  }, [open]);

  const startCommentFromSelection = () => {
    if (!floatingSel) return;
    setEditingCommentId(null);
    setEditNoteText("");
    setDraft({ quote: floatingSel.quote, lineRange: floatingSel.lineRange });
    setNoteText("");
    setFloatingSel(null);
    setCommentsOpen(true);
    window.getSelection()?.removeAllRanges();
  };

  const handleSelectLine = (lineNum: number, e: MouseEvent<HTMLButtonElement>) => {
    if (!open) return;
    setFloatingSel(null);
    const isRangeExtend = e.shiftKey && anchorLine !== null;
    if (!isRangeExtend) {
      const existing = findCommentForLine(openComments, lineNum);
      if (existing) {
        startEditComment(existing);
        return;
      }
    }
    let start = lineNum;
    let end = lineNum;
    if (isRangeExtend) {
      start = Math.min(anchorLine, lineNum);
      end = Math.max(anchorLine, lineNum);
      const exactExisting = openComments.find(
        (c) => c.lineRange?.start === start && c.lineRange?.end === end,
      );
      if (exactExisting) {
        startEditComment(exactExisting);
        return;
      }
    } else {
      setAnchorLine(lineNum);
    }
    setEditingCommentId(null);
    setEditNoteText("");
    const excerpt = rawLines.slice(start - 1, end).join("\n").trim();
    const quote = excerpt || `Line ${start}`;
    setDraft({ quote, lineRange: { start, end } });
    setNoteText("");
    setCommentsOpen(true);
    setFocusedCommentId(null);
  };

  const saveDraft = () => {
    if (!open || !draft) return;
    const note = noteText.trim();
    if (!note) return;
    const created = addArtifactComment({
      artifactName: artifactKey(open),
      artifactVersion: open.version,
      quote: draft.quote,
      ...(draft.lineRange ? { lineRange: draft.lineRange } : {}),
      note,
    });
    setDraft(null);
    setNoteText("");
    setAnchorLine(null);
    setFocusedCommentId(created.id);
    setCommentsOpen(true);
  };

  const onNoteKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      saveDraft();
    } else if (e.key === "Escape") {
      setDraft(null);
      setNoteText("");
    }
  };

  const startEditComment = (comment: ArtifactComment) => {
    setDraft(null);
    setNoteText("");
    setAnchorLine(null);
    setCommentsOpen(true);
    setFocusedCommentId(comment.id);
    setEditingCommentId(comment.id);
    setEditNoteText(comment.note);
  };

  const cancelEditComment = () => {
    setEditingCommentId(null);
    setEditNoteText("");
  };

  const saveEditComment = () => {
    if (!editingCommentId) return;
    const trimmed = editNoteText.trim();
    if (!trimmed) return;
    updateArtifactComment(editingCommentId, trimmed);
    setEditingCommentId(null);
    setEditNoteText("");
  };

  const onEditKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      saveEditComment();
    } else if (e.key === "Escape") {
      e.preventDefault();
      cancelEditComment();
    }
  };

  const jumpToComment = (comment: ArtifactComment) => {
    setFocusedCommentId(comment.id);
    if (!comment.lineRange) return;
    const scrollToLine = (ln: number) => {
      const el = readerBodyRef.current?.querySelector(`[data-line="${ln}"]`);
      el?.scrollIntoView({ behavior: "smooth", block: "center" });
    };
    if (effectiveMode !== "lines") {
      setViewMode("lines");
      setTimeout(() => scrollToLine(comment.lineRange!.start), 40);
    } else {
      scrollToLine(comment.lineRange.start);
    }
  };

  const isArtifactAttached = Boolean(openKey && attachedArtifact && artifactKey(attachedArtifact) === openKey);

  const count = shown?.length ?? 0;

  return (
    <main className="content-page">
      <div className="page-intro">
        <h1>Artifacts</h1>
        <p className="page-subtitle">Your thinking, turned into something you can build on.</p>
      </div>

      <div className="artifacts-frame">
        <aside className="artifacts-sidebar">
          <div className="artifacts-sidebar-head">
            <span>Saved artifacts</span>
            <span className="count-badge">{count}</span>
          </div>
          {teams.length > 0 && (
            <select
              className="artifacts-scope"
              value={scope}
              onChange={(e) => setScope(e.target.value)}
              aria-label="Show artifacts of"
            >
              <option value={ALL}>All artifacts</option>
              <option value={MINE}>Mine</option>
              {teams.map((t) => (
                <option key={t} value={t}>
                  Team {t}
                </option>
              ))}
            </select>
          )}

          {shown === null ? (
            <div className="artifacts-empty-list">
              <p className="muted-copy">{loadFailed ? "Unable to load artifacts." : "Loading…"}</p>
            </div>
          ) : shown.length === 0 ? (
            <div className="artifacts-empty-list">
              <DocumentIcon size={24} className="empty-icon" />
              <strong>Nothing saved yet</strong>
              <p>Artifacts created in chat will appear here.</p>
            </div>
          ) : (
            <ul className="artifacts-list">
              {shown.map((a) => {
                const key = artifactKey(a);
                const cCount = commentsByArtifact.get(key)?.length ?? 0;
                const active = openKey === key || loadingArtifact === key;
                const metaParts: string[] = [];
                if (a.state) metaParts.push(a.state);
                if (a.created_at) metaParts.push(formatWhen(a.created_at));
                if (cCount > 0) metaParts.push(`${cCount} comment${cCount === 1 ? "" : "s"}`);
                return (
                  <li key={key} className={active ? "active" : ""}>
                    <button type="button" className="artifact-item-btn" onClick={() => view(key)}>
                      <span className="artifact-item-name">
                        {a.name}
                        {a.team && <span className="team-badge">{a.team}</span>}
                      </span>
                      {metaParts.length > 0 && (
                        <span className="artifact-item-meta">{metaParts.join(" · ")}</span>
                      )}
                    </button>
                    {!a.team && (
                      <button
                        type="button"
                        className="session-icon-btn danger-hover"
                        aria-label={`Delete ${a.name}`}
                        title={`Delete ${a.name}`}
                        onClick={() => remove(a.name)}
                      >
                        <TrashIcon size={14} />
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </aside>

        <section className="artifacts-preview">
          {open ? (
            <div className="artifact-reader">
              <div className="artifact-reader-head">
                <div>
                  <h2>
                    {open.name}
                    {open.team && <span className="team-badge">{open.team}</span>}
                  </h2>
                  <span className="artifact-meta-note">
                    {open.team
                      ? `Team ${open.team}'s artifact, written by the platform · kept 30 days after its last update`
                      : "Deleted 7 days after writing"}
                  </span>
                </div>

                <div className="artifact-head-actions">
                  {isMarkdown && (
                    <div className="segmented-toggle" role="tablist" aria-label="Document view mode">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={viewMode === "preview"}
                        className={viewMode === "preview" ? "active" : ""}
                        onClick={() => {
                          setViewMode("preview");
                          setFloatingSel(null);
                        }}
                      >
                        Preview
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={viewMode === "lines"}
                        className={viewMode === "lines" ? "active" : ""}
                        onClick={() => {
                          setViewMode("lines");
                          setFloatingSel(null);
                        }}
                      >
                        Lines
                      </button>
                    </div>
                  )}

                  <button
                    type="button"
                    className={`btn-ghost btn-sm artifact-comments-toggle ${commentsOpen ? "active" : ""}`}
                    onClick={() => setCommentsOpen((v) => !v)}
                  >
                    <CommentIcon size={14} />
                    <span>Comments</span>
                    {openComments.length > 0 && (
                      <span className="count-badge">{openComments.length}</span>
                    )}
                  </button>

                  <button
                    type="button"
                    className={`btn-sm ${isArtifactAttached ? "btn-tinted artifact-used-btn" : "btn-ghost artifact-use-btn"}`}
                    onClick={() => {
                      if (isArtifactAttached) clearAttachedArtifact();
                      else useArtifactInChat(open.team ? { name: open.name, team: open.team } : { name: open.name });
                    }}
                    title={
                      isArtifactAttached
                        ? "Remove this artifact from chat"
                        : activeChatId
                          ? "Attach this artifact (and all its comments) to your next message in the current chat session"
                          : "Attach this artifact (and all its comments) to a new chat session"
                    }
                  >
                    {isArtifactAttached ? (
                      <>
                        <CheckIcon size={13} />
                        <span>Used in chat</span>
                      </>
                    ) : (
                      <>
                        <span>Use in chat</span>
                        <ArrowRightIcon size={13} />
                      </>
                    )}
                  </button>

                  {!open.team && (
                    <button
                      type="button"
                      className="btn-ghost btn-sm danger"
                      onClick={() => remove(open.name)}
                    >
                      <TrashIcon size={14} />
                      <span>Delete</span>
                    </button>
                  )}
                </div>
              </div>

              <div className={`artifact-reader-split ${commentsOpen ? "with-comments" : ""}`}>
                <div
                  className="artifact-reader-body"
                  ref={readerBodyRef}
                  onMouseUp={inspectTextSelection}
                  onKeyUp={inspectTextSelection}
                >
                  {floatingSel && (
                    <button
                      type="button"
                      className="selection-comment-fab"
                      style={{ top: `${floatingSel.top}px`, left: `${floatingSel.left}px` }}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={startCommentFromSelection}
                    >
                      <CommentIcon size={13} />
                      <span>Add comment</span>
                    </button>
                  )}

                  <div className="artifact-selection-tip">
                    {effectiveMode === "lines"
                      ? "Click a line number (Shift+click for a range) to add or edit a comment, or highlight text."
                      : "Highlight any text to add a comment, or switch to Lines to select specific lines."}
                  </div>

                  <div ref={docContentRef}>
                    {effectiveMode === "preview" ? (
                      <article className="markdown-body">
                        <Markdown>{open.content}</Markdown>
                      </article>
                    ) : (
                      <div className="artifact-lines-view" role="list" aria-label="Document lines">
                        {rawLines.map((line, index) => {
                          const lineNum = index + 1;
                          const commentCount = commentedLines.get(lineNum) ?? 0;
                          const lineComment = findCommentForLine(openComments, lineNum);
                          const isFocused =
                            focusedRange !== undefined &&
                            lineNum >= focusedRange.start &&
                            lineNum <= focusedRange.end;
                          return (
                            <div
                              key={lineNum}
                              data-line={lineNum}
                              role="listitem"
                              className={`doc-line-row ${commentCount > 0 ? "has-comment" : ""} ${isFocused ? "focused" : ""}`}
                            >
                              <button
                                type="button"
                                className="doc-line-gutter"
                                onClick={(e) => handleSelectLine(lineNum, e)}
                                title={
                                  lineComment
                                    ? `Edit comment on line ${lineNum}`
                                    : `Comment on line ${lineNum} (Shift+click for range)`
                                }
                                aria-label={
                                  lineComment
                                    ? `Edit comment on line ${lineNum}`
                                    : `Comment on line ${lineNum}`
                                }
                              >
                                <span className="doc-line-add" aria-hidden="true">
                                  {lineComment ? <EditIcon size={11} /> : <PlusIcon size={11} />}
                                </span>
                                <span className="doc-line-num">{lineNum}</span>
                                {commentCount > 0 && (
                                  <span className="doc-line-dot" aria-hidden="true" />
                                )}
                              </button>
                              <span
                                className="doc-line-text"
                                onClick={() => {
                                  if (!lineComment) return;
                                  const sel = window.getSelection();
                                  if (sel && !sel.isCollapsed) return;
                                  startEditComment(lineComment);
                                }}
                              >
                                {line || " "}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                </div>

                {commentsOpen && (
                  <aside className="artifact-comments-pane" aria-label="Document comments">
                    <div className="artifact-comments-head">
                      <span>Comments</span>
                      <span className="count-badge">{openComments.length}</span>
                    </div>

                    <div className="artifact-comments-scroll">
                      {draft && (
                        <div className="comment-draft-card">
                          <div className="comment-draft-head">
                            <strong>New comment</strong>
                            {draft.lineRange && (
                              <span className="comment-line-badge">
                                {formatLineRange(draft.lineRange)}
                              </span>
                            )}
                          </div>
                          <blockquote className="comment-quote-box">
                            {truncateExcerpt(draft.quote, 160)}
                          </blockquote>
                          <textarea
                            ref={noteInputRef}
                            className="comment-draft-input"
                            rows={3}
                            value={noteText}
                            onChange={(e) => setNoteText(e.target.value)}
                            onKeyDown={onNoteKeyDown}
                            placeholder="Write your comment about this selection…"
                            aria-label="Comment text"
                          />
                          <div className="comment-draft-actions">
                            <button
                              type="button"
                              className="btn-ghost btn-sm"
                              onClick={() => {
                                setDraft(null);
                                setNoteText("");
                              }}
                            >
                              Cancel
                            </button>
                            <button
                              type="button"
                              className="btn-primary btn-sm"
                              disabled={!noteText.trim()}
                              onClick={saveDraft}
                            >
                              Save comment
                            </button>
                          </div>
                        </div>
                      )}

                      {openComments.length === 0 && !draft ? (
                        <div className="comments-empty-state">
                          <CommentIcon size={20} className="empty-icon" />
                          <strong>No comments yet</strong>
                          <p>
                            Highlight text in the document or click a line number in Lines view to
                            add comments. All comments are included when you attach this artifact in
                            chat.
                          </p>
                        </div>
                      ) : (
                        <ul className="comments-card-list">
                          {openComments.map((c) => {
                            const loc = formatLineRange(c.lineRange);
                            const active = focusedCommentId === c.id;
                            const isEditing = editingCommentId === c.id;
                            return (
                              <li
                                key={c.id}
                                className={`comment-card ${active ? "active" : ""} ${isEditing ? "editing" : ""}`}
                              >
                                <div className="comment-card-head">
                                  <button
                                    type="button"
                                    className="comment-card-loc-btn"
                                    onClick={() => jumpToComment(c)}
                                    title="Highlight in document"
                                  >
                                    {loc && <span className="comment-line-badge">{loc}</span>}
                                    <span className="comment-card-time">
                                      {formatWhen(c.createdAt)}
                                      {c.updatedAt && (
                                        <span className="comment-card-edited"> · edited</span>
                                      )}
                                    </span>
                                  </button>
                                  <div className="comment-card-actions">
                                    {!isEditing && (
                                      <button
                                        type="button"
                                        className="session-icon-btn"
                                        aria-label="Edit comment"
                                        title="Edit comment"
                                        onClick={() => startEditComment(c)}
                                      >
                                        <EditIcon size={13} />
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      className="session-icon-btn danger-hover"
                                      aria-label="Delete comment"
                                      title="Delete comment"
                                      onClick={() => {
                                        if (isEditing) cancelEditComment();
                                        deleteArtifactComment(c.id);
                                      }}
                                    >
                                      <TrashIcon size={13} />
                                    </button>
                                  </div>
                                </div>

                                <blockquote
                                  className="comment-quote-box clickable"
                                  onClick={() => jumpToComment(c)}
                                >
                                  {truncateExcerpt(c.quote, 140)}
                                </blockquote>

                                {isEditing ? (
                                  <>
                                    <textarea
                                      ref={editInputRef}
                                      className="comment-draft-input"
                                      rows={3}
                                      value={editNoteText}
                                      onChange={(e) => setEditNoteText(e.target.value)}
                                      onKeyDown={onEditKeyDown}
                                      placeholder="Edit your comment…"
                                      aria-label="Edit comment text"
                                    />
                                    <div className="comment-draft-actions">
                                      <button
                                        type="button"
                                        className="btn-ghost btn-sm"
                                        onClick={cancelEditComment}
                                      >
                                        Cancel
                                      </button>
                                      <button
                                        type="button"
                                        className="btn-primary btn-sm"
                                        disabled={!editNoteText.trim()}
                                        onClick={saveEditComment}
                                      >
                                        Save
                                      </button>
                                    </div>
                                  </>
                                ) : (
                                  <p
                                    className="comment-card-note"
                                    onDoubleClick={() => startEditComment(c)}
                                    title="Double-click to edit"
                                  >
                                    {c.note}
                                  </p>
                                )}
                              </li>
                            );
                          })}
                        </ul>
                      )}
                    </div>
                  </aside>
                )}
              </div>
            </div>
          ) : loadingArtifact ? (
            <div className="artifacts-empty-hero">
              <div className="hero-emblem" aria-hidden="true">
                <DocumentIcon size={26} />
              </div>
              <h2>Opening {loadingArtifact}…</h2>
              <p>Loading document and comments.</p>
            </div>
          ) : (
            <div className="artifacts-empty-hero">
              <div className="hero-emblem" aria-hidden="true">
                <DocumentIcon size={26} />
              </div>
              <h2>A home for your best thinking.</h2>
              <p>
                {items && items.length > 0
                  ? "Select an artifact from the list to read it."
                  : "Artifacts generated by agents during your chats will appear here automatically."}
              </p>
              <div className="artifacts-tags">
                <span>
                  <BookIcon size={13} />
                  Requirements
                </span>
                <span>
                  <DocumentIcon size={13} />
                  Design specs
                </span>
                <span>
                  <CodeIcon size={13} />
                  Technical notes
                </span>
              </div>
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
