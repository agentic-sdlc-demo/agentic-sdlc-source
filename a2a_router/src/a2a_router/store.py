"""The router's records under `a2a/` of the artifact bucket (DEC-0003, DEC-0017), deleted after 7 days:

- `tasks/<user>/<task>.json`: each A2A task, so a task waiting on the user (input-required, for hours when a
  workflow waits on a merge) is found again on any instance after Cloud Run scaled to zero. A user's tasks are
  under their own ID, so another user's task is never found (the SDK's owner is the verified user).
- `contexts/<user>/<context>.json`: the user_agent session an A2A conversation (`contextId`) continues.
"""

import hashlib
import re
from typing import Any

from a2a.server.context import ServerCallContext
from a2a.server.tasks.task_store import TaskStore
from a2a.types import ListTasksRequest, ListTasksResponse, Task
from google.protobuf import json_format
from sdlc_service.objects import JsonObjects

ID = re.compile(r"^[A-Za-z0-9._:-]{1,200}$")


def _key(value: str) -> str:
    """A safe object name part for an ID the client chose."""
    return value if ID.match(value) else hashlib.sha256(value.encode()).hexdigest()


def owner(context: ServerCallContext) -> str:
    name = context.user.user_name if context.user and context.user.is_authenticated else ""
    if not name or not ID.match(name):
        raise PermissionError("no verified user")
    return name


class ObjectTaskStore(TaskStore):
    def __init__(self, objects: JsonObjects) -> None:
        self.objects = objects

    def _name(self, task_id: str, context: ServerCallContext) -> str:
        return f"tasks/{owner(context)}/{_key(task_id)}.json"

    async def save(self, task: Task, context: ServerCallContext) -> None:
        await self.objects.write(self._name(task.id, context), {"task": json_format.MessageToDict(task)})

    async def get(self, task_id: str, context: ServerCallContext) -> Task | None:
        found = await self.objects.read(self._name(task_id, context))
        if not found:
            return None
        return json_format.ParseDict(found["task"], Task(), ignore_unknown_fields=True)

    async def list(self, params: ListTasksRequest, context: ServerCallContext) -> ListTasksResponse:
        return ListTasksResponse()  # listing is not offered; a client follows the tasks it started

    async def delete(self, task_id: str, context: ServerCallContext) -> None:
        await self.objects.delete(self._name(task_id, context))


class Conversations:
    """contextId -> the user's user_agent session."""

    def __init__(self, objects: JsonObjects) -> None:
        self.objects = objects

    async def session_of(self, user_id: str, context_id: str) -> str | None:
        found: dict[str, Any] | None = await self.objects.read(f"contexts/{user_id}/{_key(context_id)}.json")
        return str(found["session_id"]) if found and found.get("session_id") else None

    async def remember(self, user_id: str, context_id: str, session_id: str) -> None:
        await self.objects.write(f"contexts/{user_id}/{_key(context_id)}.json", {"session_id": session_id})
