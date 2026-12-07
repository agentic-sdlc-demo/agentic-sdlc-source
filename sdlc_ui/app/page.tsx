"use client";

import "@copilotkit/react-core/v2/styles.css";

import { CopilotChat, CopilotKit } from "@copilotkit/react-core/v2";
import { useMemo, useState } from "react";

import { ChatComposer, ChatHero, ConnectionsFooter, FigmaChatView } from "@/components/ChatView";
import { clockFor, timedMessageView } from "@/components/TimedMessages";
import { ToolCards } from "@/components/ToolCards";
import { WorkflowQuestions } from "@/components/WorkflowQuestions";
import { useWorkspace } from "@/components/WorkspaceContext";
import { artifactKey, buildPromptMessage, commentsForArtifact } from "@/lib/artifactComments";
import { latestTurn } from "@/lib/client";
import { startersFor } from "@/lib/starters";

// A chat is a runtime session of the signed-in user (FR-AGT-005, FR-WFL-009).
// On the empty "New conversation" screen the user can pick a team, attach a starter suggestion
// or one artifact (with all its saved comments), and provide their prompt.
export default function ChatPage() {
  const {
    activeChatId,
    selectedTeam,
    scopeTools,
    connectionsSummary,
    artifactComments,
    attachedArtifact,
    clearAttachedArtifact,
    refreshChats,
    notifyError,
    createAndSend,
    setTeamModalOpen,
    setArtifactModalOpen,
  } = useWorkspace();

  const [draft, setDraft] = useState("");
  const [selectedStarterId, setSelectedStarterId] = useState<string | null>(null);

  const starters = useMemo(() => startersFor(selectedTeam, scopeTools), [selectedTeam, scopeTools]);
  const selectedStarter = useMemo(
    () => starters.find((s) => s.id === selectedStarterId) ?? null,
    [starters, selectedStarterId],
  );
  const attachedCommentCount = useMemo(
    () => (attachedArtifact ? commentsForArtifact(artifactComments, artifactKey(attachedArtifact)).length : 0),
    [artifactComments, attachedArtifact],
  );

  const messageView = useMemo(
    () => (activeChatId ? timedMessageView(clockFor(activeChatId)) : undefined),
    [activeChatId],
  );

  const handleHomeSend = (text: string) => {
    const message = buildPromptMessage(selectedStarter, attachedArtifact, artifactComments, text);
    if (!message) return;
    const artifactName = attachedArtifact ? artifactKey(attachedArtifact) : null;
    setSelectedStarterId(null);
    clearAttachedArtifact();
    // The chat is named after what the user typed, not the composed prompt.
    void createAndSend(message, undefined, artifactName, text);
  };

  return (
    <CopilotKit
      runtimeUrl="/api/copilotkit"
      useSingleEndpoint={false}
      showDevConsole={false}
      enableInspector={false}
      messageFilter={latestTurn}
    >
      <WorkflowQuestions />
      <ToolCards />

      <section className="chat-pane">
        {activeChatId ? (
          <CopilotChat
            key={activeChatId}
            threadId={activeChatId}
            chatView={FigmaChatView}
            messageView={messageView}
            onError={(event) => {
              const cause = (event as { error?: unknown } | undefined)?.error;
              notifyError(cause ?? new Error("Could not reach the assistant."), {
                title: "Chat error",
                dedupeKey: "chat-runtime-error",
              });
              refreshChats();
            }}
            labels={{ chatInputPlaceholder: "Ask about requirements, designs, decisions, or code…" }}
          />
        ) : (
          <ChatHero
            team={selectedTeam}
            starters={starters}
            selectedStarterId={selectedStarter?.id ?? null}
            onSelectStarter={(starter) => setSelectedStarterId(starter?.id ?? null)}
            composer={
              <ChatComposer
                value={draft}
                onChange={setDraft}
                onSend={handleHomeSend}
                team={selectedTeam}
                onOpenTeamPicker={() => setTeamModalOpen(true)}
                selectedStarter={selectedStarter}
                onClearStarter={() => setSelectedStarterId(null)}
                attachedArtifact={attachedArtifact}
                attachedArtifactCommentCount={attachedCommentCount}
                onOpenArtifactPicker={() => setArtifactModalOpen(true)}
                onClearArtifact={clearAttachedArtifact}
                footerRight={<ConnectionsFooter summary={connectionsSummary} />}
              />
            }
          />
        )}
      </section>
    </CopilotKit>
  );
}
