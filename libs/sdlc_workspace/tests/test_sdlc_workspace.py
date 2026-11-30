import asyncio
from pathlib import Path

import httpx
import pytest
from sdlc_workspace import RUN_API, JobRunner, WorkspaceFailed

JOB = "projects/p/locations/r/jobs/sdlc-test-code-workspace"
EXECUTION = f"{JOB}/executions/sdlc-test-code-workspace-abc"


class Token:
    valid, token = True, "t"


def runner(answers):
    seen = []

    def api(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url)))
        status, body = answers.pop(0)
        return httpx.Response(status, json=body)

    job = JobRunner(JOB, 60, httpx.AsyncClient(transport=httpx.MockTransport(api)), Token())
    job.poll_seconds = 0
    return job, seen


def started(name=EXECUTION):
    return 200, {"name": "projects/p/locations/r/operations/1", "metadata": {"name": name}}


def test_the_execution_is_followed_not_the_operation():
    job, seen = runner([started(), (200, {}), (200, {"completionTime": "t", "succeededCount": 1})])
    asyncio.run(job.run(Path("request.json"), "artifacts/system/runs/r/workspace-1"))
    assert seen == [
        ("POST", f"{RUN_API}/{JOB}:run"),
        ("GET", f"{RUN_API}/{EXECUTION}"),
        ("GET", f"{RUN_API}/{EXECUTION}"),
    ]


@pytest.mark.parametrize(
    "answers, message",
    [
        ([(403, {})], "Cloud Run answered 403 starting the job"),
        ([started(), (403, {})], "Cloud Run answered 403 reading the execution"),
        ([started("projects/p/locations/r/jobs/other/executions/x")], "Cloud Run did not name the job's execution"),
        ([started(), (200, {"completionTime": "t", "failedCount": 1})], "the Code Workspace execution failed to run"),
    ],
)
def test_a_failure_names_its_step(answers, message):
    job, _ = runner(answers)
    with pytest.raises(WorkspaceFailed) as failed:
        asyncio.run(job.run(Path("request.json"), "artifacts/system/runs/r/workspace-1"))
    assert failed.value.message == message
