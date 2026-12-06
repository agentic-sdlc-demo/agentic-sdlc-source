"""Handing a matched event to a run, and following the run on the event agents' Agent Runtime (DEC-0015, DEC-0019).

The webhook or request is answered at once: each run is written under `events/jobs/` and handed to an execution of
the event runner, a Cloud Run job from this image (`sdlc-event-gateway run-job`), with the job's name as its only
override. The execution creates the run's session (once: its ID is kept under `events/runs/`) with the run in the
session's state, sends the event as the run's input and follows its stream until the workflow ends. A retried
execution continues the same session, and the workflow's tools return what an earlier attempt already did instead of
doing it twice. Cloud Tasks are not used (DEC-0019).
"""

import asyncio
import json
import re
import time
from collections.abc import Mapping
from typing import Any, Protocol

import httpx

from event_gateway.store import EventStore

RUN_API = "https://run.googleapis.com/v2"
SYSTEM_USER = "system"  # the Agent Runtime user of unattended runs
# Session state keys the event agents read and forward to event_agent_mcp as headers.
STATE_KEYS = ("sdlc_team", "sdlc_subscription", "sdlc_run_id", "sdlc_event", "sdlc_inputs", "sdlc_workflow")


def run_id(delivery_id: str, subscription_id: str) -> str:
    return f"{delivery_id}:{subscription_id}"


def record_of(run: str) -> str:
    """The run's record under events/: its session, status and result."""
    return f"runs/{task_id(run, 'run')}.json"


RESULT_KEYS = ("status", "code", "reason", "repo", "number", "analysis", "pull_request", "review", "counts", "jira",
               "jira_note", "summary", "findings", "record", "issue")  # fmt: skip


def result_of(output: Any) -> dict[str, Any]:
    """What a run's final output says, kept small: what a requester is told (DEC-0018)."""
    if not isinstance(output, dict):
        return {}
    kept = {k: output[k] for k in RESULT_KEYS if k in output and output[k] is not None}
    text = json.dumps(kept, default=str)
    return json.loads(text) if len(text) <= 8_000 else {"status": str(output.get("status") or "")}


def task_id(delivery_id: str, subscription_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "-", f"{delivery_id}-{subscription_id}")[:400]


class Credentials:
    """Google access tokens of the service's own identity, refreshed when needed."""

    def __init__(self, credentials=None) -> None:
        self._credentials = credentials

    async def token(self) -> str:
        if self._credentials is None:
            import google.auth

            self._credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        if not self._credentials.valid:
            import google.auth.transport.requests

            await asyncio.to_thread(self._credentials.refresh, google.auth.transport.requests.Request())
        return self._credentials.token


class Queue(Protocol):
    async def enqueue(self, name: str, job: dict[str, Any]) -> bool: ...


class JobQueue:
    """One execution of the event runner job per run: the run is written to `jobs/<name>.json` of the events store,
    and the execution gets `RUN_JOB=<that name>` as its only override. Nothing waits for it."""

    def __init__(self, job: str, store: EventStore, credentials: "Credentials", client=None) -> None:
        self.job, self.store, self.credentials = job, store, credentials
        self.client = client or httpx.AsyncClient(timeout=30)

    async def enqueue(self, name: str, job: dict[str, Any]) -> bool:
        path = f"jobs/{name}.json"
        await self.store.write(path, job)
        body = {"overrides": {"containerOverrides": [{"env": [{"name": "RUN_JOB", "value": path}]}], "taskCount": 1}}
        response = await self.client.post(
            f"{RUN_API}/{self.job}:run",
            json=body,
            headers={"Authorization": f"Bearer {await self.credentials.token()}"},
        )
        response.raise_for_status()
        return True


class InlineQueue:
    """The local environment: the run starts in this process, as the event runner would start it."""

    def __init__(self, start) -> None:
        self.start = start
        self.started: list[asyncio.Task] = []

    async def enqueue(self, name: str, job: dict[str, Any]) -> bool:
        self.started.append(asyncio.create_task(self.start(job)))
        return True


class Runner:
    """Starts and follows one run of an event agent's workflow on Agent Runtime: each agent on its own engine
    (`AGENT_URLS`, DEC-0030), the run's agent named by its subscription."""

    # Agent Runtime intermittently refuses an engine its own session store (403 inside the engine, seen in
    # development): a new session is left to settle, and a call or stream that fails is tried again within the run.
    SETTLE_SECONDS = 5.0
    RETRY_SECONDS = (10.0, 30.0, 60.0)

    def __init__(
        self,
        agent_urls: Mapping[str, str] | str,
        store: EventStore,
        credentials: Credentials | None,
        client=None,
        *,
        settle_seconds: float | None = None,
        retry_seconds: tuple[float, ...] | None = None,
    ) -> None:
        if isinstance(agent_urls, str):  # one engine: ci_workflow_agent's (before DEC-0030)
            agent_urls = {"ci_workflow_agent": agent_urls}
        self.agent_urls, self.store, self.credentials = dict(agent_urls), store, credentials
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(30, read=600))
        self.settle_seconds = self.SETTLE_SECONDS if settle_seconds is None else settle_seconds
        self.retry_seconds = self.RETRY_SECONDS if retry_seconds is None else retry_seconds

    def has_agent(self, agent: str) -> bool:
        return bool(self.agent_urls.get(agent))

    def _url(self, job: Mapping[str, Any]) -> str:
        url = self.agent_urls.get(str(job.get("agent") or "ci_workflow_agent"))
        if not url:
            raise RuntimeError(f"no engine for {job.get('agent')!r}")
        return url

    async def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.credentials is not None:
            headers["Authorization"] = f"Bearer {await self.credentials.token()}"
        return headers

    async def _query(self, url: str, method: str, payload: Mapping[str, Any]) -> Any:
        response = await self.client.post(
            f"{url}:query", json={"class_method": method, "input": payload}, headers=await self._headers()
        )
        response.raise_for_status()
        return response.json().get("output")

    async def session(self, job: Mapping[str, Any]) -> tuple[str, bool]:
        """The run's session: created once, then the same one for every retry of the task. (id, created)."""
        record_name = record_of(job["run_id"])
        record = await self.store.read(record_name)
        if record and record.get("session_id"):
            return record["session_id"], False
        state = {
            "sdlc_team": job["team"],
            "sdlc_subscription": job["subscription"],
            "sdlc_run_id": job["run_id"],
            "sdlc_event": job["event"],
            "sdlc_inputs": job["inputs"],
            "sdlc_workflow": job["workflow"],
        }
        created = None
        for wait in (*self.retry_seconds, None):
            try:
                created = await self._query(
                    self._url(job), "async_create_session", {"user_id": SYSTEM_USER, "state": state}
                )
                break
            except httpx.HTTPError:
                if wait is None:
                    raise
                await asyncio.sleep(wait)
        session_id = str((created or {}).get("id") or "")
        if not session_id:
            raise RuntimeError("the agent runtime returned no session")
        await self.store.write(record_name, {"session_id": session_id, "run_id": job["run_id"], "status": "running"})
        return session_id, True

    async def _stream(self, job: Mapping[str, Any], session_id: str, resumed: bool, deadline: float):
        """One stream of the run; (events, errors, the workflow's result or None)."""
        message = json.dumps(
            {"workflow": job["workflow"], "inputs": job["inputs"], "event": job["event"], "resumed": resumed}
        )
        payload = {"user_id": SYSTEM_USER, "session_id": session_id, "message": message}
        events, errors, output = 0, 0, None
        async with self.client.stream(
            "POST",
            f"{self._url(job)}:streamQuery?alt=sse",
            json={"class_method": "async_stream_query", "input": payload},
            headers=await self._headers(),
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                text = line.strip().removeprefix("data:").strip()
                if not text or text.startswith(":"):
                    continue
                events += 1
                try:
                    item = json.loads(text)
                except ValueError:
                    continue
                if isinstance(item, dict) and (item.get("error_code") or item.get("error")):
                    errors += 1
                # The workflow's result has a status; a step's output (the route's inputs) has not.
                if isinstance(item, dict) and isinstance(item.get("output"), dict) and item["output"].get("status"):
                    output = item["output"]
                if time.monotonic() > deadline:
                    break
        return events, errors, output

    async def run(self, job: Mapping[str, Any]) -> dict[str, Any]:
        """Runs the workflow to its end within the subscription's minutes; returns {status, events, session_id}.
        A stream that fails or ends without the workflow's result is tried again on the same session (the workflow
        is resumable) after a wait, as long as the run has time left."""
        session_id, created = await self.session(job)
        if created and self.settle_seconds:
            await asyncio.sleep(self.settle_seconds)  # a new session is not always readable at once
        deadline = time.monotonic() + 60 * int(job.get("minutes") or 25)
        events, errors, output, resumed = 0, 0, None, not created
        for wait in (*self.retry_seconds, None):
            try:
                seen, failed, output = await self._stream(job, session_id, resumed, deadline)
                events, errors = events + seen, errors + failed
            except httpx.HTTPError:
                errors += 1
            if output is not None or time.monotonic() > deadline or wait is None:
                break
            if time.monotonic() + wait > deadline:
                break
            resumed = True
            await asyncio.sleep(wait)
        timed_out = time.monotonic() > deadline
        if output is None and not timed_out:
            # Still no result: recorded as failed, then raised, so the job retries the execution and the resumable
            # workflow continues the session.
            failed = {"status": "failed", "code": "no_result", "reason": "the run ended without the workflow's result"}
            record = {"session_id": session_id, "run_id": job["run_id"], "status": "failed", "result": failed}
            await self.store.write(record_of(job["run_id"]), record)
            raise RuntimeError(f"{job['run_id']}: the stream ended without the workflow's result ({errors} errors)")
        status = "timed_out" if timed_out else ("failed" if errors and output is None else "done")
        result = result_of(output)
        record = {"session_id": session_id, "run_id": job["run_id"], "status": status, "result": result}
        await self.store.write(record_of(job["run_id"]), record)
        return {"status": status, "events": events, "session_id": session_id, "result": result}
