"""One A2A message, run as one turn of the user's user_agent session (DEC-0017, FR-SURF-002, FR-SURF-003).

- The A2A conversation (`contextId`) is one user_agent session, created on its first message for the verified user
  with their email and the A2A surface in its state, so user_agent_mcp narrows the tools to that surface's.
- A message to a session that waits on a workflow question (review findings, approving a feature, a merge, a
  built change) is the answer to it; any other message is a new turn of the chat.
- The turn is streamed as the task's status: `working` while user_agent works (with the workflow or tool it
  called), `input-required` with the question as text when a workflow asks the user, `completed` with user_agent's
  answer otherwise, `failed` without details on an error.
"""

import json
from typing import Any

from a2a.helpers.proto_helpers import new_task, new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events.event_queue_v2 import EventQueue
from a2a.server.tasks.task_updater import TaskUpdater
from a2a.types import TaskState
from sdlc_logging import audit

from a2a_router.auth import A2AUser
from a2a_router.engine import (
    Engine,
    EngineError,
    answer,
    is_error,
    pending_question,
    questions,
    tool_calls,
    visible_text,
)
from a2a_router.store import Conversations

MAX_QUESTION = 1_500
FAILED = "user_agent could not answer. Please try again."
# What a workflow's question card asks, by its kind, as one short line to put after its own message.
HINTS = {
    "review_findings": "Reply with the IDs to apply (or 'all'), with any changes of your own, or 'stop'.",
    "team_scope": "Reply yes or no.",
    "merge_wait": "Reply 'merged' once a person has merged it, or 'cancel'.",
    "feature_approval": "Reply 'yes' with the epic's key (or 'create' for the proposed epic), or 'no'.",
    "implementation_review": "Reply 'ok' to keep the change, or say what to change.",
}


def question_text(call: dict[str, Any], sdlc_ui_url: str, session_id: str) -> str:
    """A workflow's question as short text: its message, what the card would list, and a link to the chat in sdlc_ui
    where the document is long (FR-SURF-003)."""
    args = call.get("args") or {}
    payload = args.get("payload") or {}
    lines = [str(args.get("message") or "user_agent needs your answer.")]
    kind = payload.get("kind")
    if kind == "review_findings":
        for f in (payload.get("findings") or [])[:12]:
            lines.append(f"- {f.get('id')} ({f.get('severity')}, {f.get('location')}): {f.get('problem')}")
    elif kind == "feature_approval":
        epics = ", ".join(f"{e.get('key')} {e.get('summary', '')}".strip() for e in payload.get("epics") or [])
        if epics:
            lines.append(f"Open epics: {epics}")
        proposed = (payload.get("proposed_epic") or {}).get("summary")
        if proposed:
            lines.append(f"Proposed epic: {proposed}")
    elif kind == "implementation_review":
        files = ", ".join(payload.get("files") or [])
        lines.append(f"{payload.get('title') or ''}: {payload.get('summary') or ''}".strip(": "))
        if files:
            lines.append(f"Files: {files}")
    if kind in HINTS:
        lines.append(HINTS[kind])
    text = "\n".join(lines)
    if len(text) > MAX_QUESTION and sdlc_ui_url:
        text = text[:MAX_QUESTION] + f"…\nThe whole question is in sdlc_ui: {sdlc_ui_url}/?chat={session_id}"
    return text


class UserAgentExecutor(AgentExecutor):
    def __init__(self, engine: Engine, conversations: Conversations, sdlc_ui_url: str = "") -> None:
        self.engine, self.conversations, self.sdlc_ui_url = engine, conversations, sdlc_ui_url

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user = context.call_context.user
        if not isinstance(user, A2AUser):
            raise PermissionError("no verified user")
        who = user.identity
        task_id, context_id = context.task_id or "", context.context_id or ""
        if context.current_task is None:
            await event_queue.enqueue_event(new_task(task_id, context_id, TaskState.TASK_STATE_SUBMITTED))
        updater = TaskUpdater(event_queue, task_id, context_id)
        fields = {"user_id": who.user_id, "surface": who.surface, "task_id": task_id}
        try:
            session_id = await self.conversations.session_of(who.user_id, context_id)
            session = await self.engine.get_session(who.user_id, session_id) if session_id else None
            if session is None:
                session_id = await self.engine.create_session(who.user_id, who.email, who.surface)
                await self.conversations.remember(who.user_id, context_id, session_id)
            text = context.get_user_input()
            pending = pending_question(session)
            message: Any = answer(pending["id"], text) if pending else text
            audit("a2a.turn", answer=bool(pending), **fields)
            await updater.start_work()
            last_text, asked = "", None
            async for event in self.engine.stream(who.user_id, session_id, message):
                if is_error(event):
                    await updater.failed(new_text_message(FAILED, context_id=context_id, task_id=task_id))
                    audit("a2a.turn_failed", **fields)
                    return
                for name in tool_calls(event):
                    note = new_text_message(f"Working: {name}", context_id=context_id, task_id=task_id)
                    await updater.update_status(TaskState.TASK_STATE_WORKING, note)
                found = questions(event)
                if found:
                    asked = found[-1]
                said = visible_text(event)
                if said:
                    last_text = said
        except EngineError:
            await updater.failed(new_text_message(FAILED, context_id=context_id, task_id=task_id))
            audit("a2a.turn_failed", **fields)
            return
        if asked:
            question = question_text(asked, self.sdlc_ui_url, session_id)
            await updater.requires_input(new_text_message(question, context_id=context_id, task_id=task_id))
            kind = str(((asked.get("args") or {}).get("payload") or {}).get("kind"))
            audit("a2a.input_required", kind=kind, **fields)
            return
        reply = last_text or json.dumps({"status": "done"})
        await updater.complete(new_text_message(reply, context_id=context_id, task_id=task_id))
        audit("a2a.turn_done", **fields)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id or "", context.context_id or "")
        await updater.cancel()
