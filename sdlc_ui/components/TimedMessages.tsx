"use client";

// The chat's message list with Agentic's Figma branding and per-turn elapsed timings (lib/timing.ts).

import {
  CopilotChatAssistantMessage,
  CopilotChatMessageView,
  CopilotChatUserMessage,
} from "@copilotkit/react-core/v2";
import { type ComponentProps, createContext, useContext } from "react";

import { formatTeamLabel, useWorkspace } from "@/components/WorkspaceContext";
import { RunClock, type TurnMarks, turnMarks } from "@/lib/timing";

type ViewProps = ComponentProps<typeof CopilotChatMessageView>;
type AssistantProps = ComponentProps<typeof CopilotChatAssistantMessage>;
type UserProps = ComponentProps<typeof CopilotChatUserMessage>;
// `running` is the chat's own run state (the message view's), not a message's: a message's `isRunning` can stay
// set after the run has ended.
type Timings = TurnMarks & { clock: RunClock; running: boolean };

const TimingContext = createContext<Timings | null>(null);
const clocks = new Map<string, RunClock>();

/** One clock per chat for as long as the page is open. */
export function clockFor(chatId: string): RunClock {
  let clock = clocks.get(chatId);
  if (!clock) {
    clock = new RunClock();
    clocks.set(chatId, clock);
  }
  return clock;
}

// A slot that renders nothing: the prompt is a plain bubble without CopilotKit's copy and edit toolbar, and answers
// have no copy button.
function NoopSlot() {
  return null;
}

// Streamdown's block controls without the copy and download buttons; a Mermaid diagram keeps fullscreen and pan/zoom.
const STREAMDOWN_CONTROLS = {
  code: false,
  table: false,
  mermaid: { copy: false, download: false, fullscreen: true, panZoom: true },
} as const;

type MarkdownProps = ComponentProps<typeof CopilotChatAssistantMessage.MarkdownRenderer>;

function AssistantMarkdownWithoutCopy(props: MarkdownProps) {
  return <CopilotChatAssistantMessage.MarkdownRenderer {...props} controls={STREAMDOWN_CONTROLS} />;
}

function FigmaUserMessageBubble({ content }: { content: string }) {
  return <div className="figma-user-bubble-content">{content}</div>;
}

function FigmaUserMessage(props: UserProps) {
  return (
    <div className="figma-user-row">
      <CopilotChatUserMessage
        {...props}
        className="figma-user-bubble"
        messageRenderer={FigmaUserMessageBubble}
        copyButton={NoopSlot}
        toolbar={NoopSlot}
      />
    </div>
  );
}

function TimedAssistant(props: AssistantProps) {
  const timings = useContext(TimingContext);
  const { selectedTeam } = useWorkspace();
  const id = props.message?.id ?? "";
  const label = timings && id ? timings.clock.label(id, timings.last.has(id)) : "";
  const showHeader = !timings || !id || timings.firstOfTurn.has(id);
  const working = timings ? timings.running && id === timings.latestFirst : Boolean(props.isRunning);
  const statusText = working ? (selectedTeam ? `Working with ${formatTeamLabel(selectedTeam)}` : "Working…") : label;
  // Without copy, the toolbar only shows when something else is on it.
  const hasToolbarActions = Boolean(
    props.onThumbsUp ||
      props.onThumbsDown ||
      props.onReadAloud ||
      props.onRegenerate ||
      props.thumbsUpButton ||
      props.thumbsDownButton ||
      props.readAloudButton ||
      props.regenerateButton ||
      props.additionalToolbarItems,
  );

  return (
    <div className="timed figma-assistant-turn">
      {showHeader && statusText && (
        <div className="assistant-head">
          <span className="assistant-sub" title={working ? undefined : "Time after your message"}>
            {statusText}
          </span>
        </div>
      )}
      <CopilotChatAssistantMessage
        {...props}
        copyButton={NoopSlot}
        toolbarVisible={(props.toolbarVisible ?? true) && hasToolbarActions}
        markdownRenderer={props.markdownRenderer ?? AssistantMarkdownWithoutCopy}
      />
    </div>
  );
}

export function timedMessageView(clock: RunClock): typeof CopilotChatMessageView {
  function TimedMessageView(props: ViewProps) {
    const messages = (props.messages ?? []) as { id: string; role?: string }[];
    clock.observe(
      messages.map((m) => m.id),
      !!props.isRunning,
      Date.now(),
    );
    return (
      <TimingContext.Provider value={{ clock, running: !!props.isRunning, ...turnMarks(messages) }}>
        <CopilotChatMessageView
          {...props}
          userMessage={FigmaUserMessage as never}
          assistantMessage={TimedAssistant as never}
        />
      </TimingContext.Provider>
    );
  }
  return Object.assign(TimedMessageView, CopilotChatMessageView) as unknown as typeof CopilotChatMessageView;
}
