"""The event gateway: verification, triage against declared subscriptions, runs named by their facts, the hand-off
and the run, with faked queue, agent runtime and Google APIs (FR-TRIG-001, DEC-0015, DEC-0018); simulated events from
sdlc_ui (FR-TRIG-006, DEC-0016); and runs requested over A2A by user_agent (DEC-0018)."""

import asyncio
import hashlib
import hmac
import json
import logging

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from event_gateway.requests import Refused, check_request
from event_gateway.runs import Credentials, JobQueue, Runner, record_of
from event_gateway.settings import Settings
from event_gateway.store import DirStore, GcsStore
from event_gateway.triage import Event, matches, run_name
from sdlc_config_store import DirSource, make_bundle, make_pointer
from sdlc_identity import GoogleTokens
from sdlc_logging import AUDIT_LOGGER
from starlette.testclient import TestClient

from event_gateway import SERVICE, create_app, create_gateway, run_job

NOW = 1_800_000_000
SECRET = "webhook-secret-never-logged"
PAT = "system-pat-never-logged"
CLOUD_SECRET = "monitoring-password-never-logged"
PROJECT = "proj-dev"
PUBLIC_URL = "https://gateway.example.test"
INVOKER = "event-gateway@proj.iam.gserviceaccount.com"
UI = "sdlc-ui@proj.iam.gserviceaccount.com"
AGENT = "user-agent@proj.iam.gserviceaccount.com"
ID = "F-20261126-refunds"
FEATURE = f"agentic-sdlc/feature/{ID}"
CONTROL = "org/payments-sdlc-control"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
REVIEW = {
    "agent": "ci_workflow_agent",
    "enabled": True,
    "event": {"provider": "github", "type": "pull_request", "action": ["opened", "synchronize", "reopened"]},
    "filters": {"repository": "any", "head_branch": "^(?:agentic-sdlc/feature/(?P<control_id>F-[0-9]{8}-[a-z0-9-]+))?"},
    "requesters": ["user_agent"],
    "writes": ["pull_request_review", "finding_task"],
    "limits": {"minutes": 15},
}
CONFIG = {
    "providers": {
        "github": {"system": "github", "edition": "cloud", "base_url": "https://api.github.com"},
        "bitbucket_cloud": {"system": "bitbucket", "edition": "cloud"},
    },
    "identity": {
        "mode": "caller_token",
        "allowed_domains": ["example.test"],
        "callers": {"sdlc_ui": [UI], "user_agent": [AGENT], "event_agents": ["agents@proj.iam.gserviceaccount.com"]},
    },
    "surfaces": {
        "sdlc_ui": {"tool_groups": []},
        "user_agent": {"tool_groups": []},
        "gemini_enterprise": {"a2a": True, "tool_groups": []},
        "event_agents": {"system": True, "tool_groups": []},
    },
    "teams": {"payments": {"roles": ["member"]}, "risk": {"roles": ["member"]}},
    "user_groups": {},
    "members": {
        "ada@example.test": {"teams": {"payments": ["member"], "risk": ["member"]}},
        "eve@example.test": {"teams": {"risk": ["member"]}},
    },
    "system": {
        "tool_groups": [],
        "sources": [],
        "teams": ["payments"],
        "machine_users": {"github": "sdlc-bot"},
        "simulation": {"teams": ["payments"]},
    },
    "team_systems": {
        "payments": {
            "control_repo": {"provider": "github", "repo": CONTROL, "system_accounts": ["sdlc-bot"]},
            "repositories": [
                {"provider": "github", "repo": "org/payments", "default_branch": "main"},
                {"provider": "github", "repo": "org/ledger", "default_branch": "main"},
                {"provider": "github", "repo": "org/docs", "default_branch": "main"},
            ],
            "google_cloud": [
                {
                    "project": PROJECT,
                    "region": "europe-west3",
                    "services": ["payments-api"],
                    "jobs": ["payments-settle"],
                    "source_repo": "org/payments",
                }
            ],
        },
        "risk": {
            "control_repo": {"provider": "github", "repo": "org/risk-sdlc-control"},
            "repositories": [],
            "google_cloud": [{"project": PROJECT, "region": "europe-west3", "services": ["risk-api"], "jobs": []}],
        },
    },
    "subscriptions": {
        "ci_implement": {
            "agent": "ci_workflow_agent",
            "workflow": "implement",
            "enabled": True,
            "event": {"provider": "github", "type": "pull_request", "action": "closed"},
            "filters": {
                "repository": "control_repo",
                "merged": True,
                "base_branch": "^main$",
                "head_branch": "^agentic-sdlc/feature/(?P<control_id>F-[0-9]{8}-[a-z0-9-]+)$",
            },
            "requesters": ["user_agent"],
            "inputs": ["repo", "feedback"],
            "writes": ["workspace_run"],
            "limits": {"minutes": 20},
        },
        "ci_security_review": {**REVIEW, "workflow": "security_review"},
        "ci_quality_review": {**REVIEW, "workflow": "quality_review"},
        # DEC-0030: operations_agent
        "ops_alert_triage": {
            "agent": "operations_agent",
            "workflow": "alert_triage",
            "enabled": True,
            "event": {"provider": "google_cloud", "type": "alert", "action": "opened"},
            "writes": ["incident_record"],
            "limits": {"minutes": 10},
        },
        "ops_deployment_check": {
            "agent": "operations_agent",
            "workflow": "deployment_check",
            "enabled": True,
            "event": {"provider": "google_cloud", "type": "deployment", "action": "ready"},
            "delay_minutes": 15,
            "writes": ["incident_record", "commit_comment"],
            "limits": {"minutes": 10},
        },
        "ops_job_failure": {
            "agent": "operations_agent",
            "workflow": "job_failure",
            "enabled": True,
            "event": {"provider": "google_cloud", "type": "job_execution", "action": "failed"},
            "writes": ["incident_record"],
            "limits": {"minutes": 10},
        },
        "ops_confirm": {
            "agent": "operations_agent",
            "workflow": "incident_confirm",
            "enabled": True,
            "event": {"provider": "github", "type": "pull_request", "action": "closed"},
            "filters": {
                "repository": "control_repo",
                "merged": True,
                "base_branch": "^main$",
                "head_branch": "^agentic-sdlc/(?P<kind>incident|bug)/(?P<fingerprint>[a-z0-9-]{1,80})$",
            },
            "requesters": ["user_agent"],
            "writes": ["incident_jira", "incident_record", "pull_request_comment"],
            "limits": {"minutes": 10},
        },
    },
}


def pr_event(head=FEATURE, repo=CONTROL, merged=True, base="main", action="closed", number=5):
    return {
        "action": action,
        "repository": {"full_name": repo},
        "sender": {"login": "grace"},
        "pull_request": {
            "number": number,
            "merged": merged,
            "merge_commit_sha": f"m{number}" if merged else None,
            "base": {"ref": base},
            "head": {"ref": head, "sha": f"h{number}"},
        },
    }


def signed(payload: dict, delivery: str = "d-1", event: str = "pull_request", secret: str = SECRET):
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    headers = {"X-GitHub-Event": event, "X-GitHub-Delivery": delivery, "X-Hub-Signature-256": signature}
    return body, headers


def id_token(email: str = INVOKER, aud: str = f"{PUBLIC_URL}/run") -> str:
    claims = {"iss": "https://accounts.google.com", "aud": aud, "sub": "77", "email": email, "email_verified": True}
    return jwt.encode({**claims, "exp": NOW + 3600}, KEY, algorithm="RS256")


def verify_locally(token: str) -> dict:
    return jwt.decode(token, KEY.public_key(), algorithms=["RS256"], options={"verify_aud": False, "verify_exp": False})


class FakeQueue:
    def __init__(self):
        self.tasks: dict[str, dict] = {}

    async def enqueue(self, name, job):
        if name in self.tasks:
            return False
        self.tasks[name] = job
        return True

    def jobs(self, subscription=None):
        return [j for j in self.tasks.values() if subscription in (None, j["subscription"])]


class FakeRunner:
    def __init__(self):
        self.jobs, self.result, self.status = [], {}, "done"
        self.agents = {"ci_workflow_agent", "operations_agent"}

    def has_agent(self, agent):
        return agent in self.agents

    async def run(self, job):
        self.jobs.append(job)
        return {"status": self.status, "events": 3, "session_id": "s-1", "result": self.result}


class FakeGitHub:
    """GitHub for the control and product repositories: pull requests by number, and the feature's folder."""

    PRS = {
        (CONTROL, 5): {"state": "closed", "merged": True, "by": "grace", "head": FEATURE, "base": "main"},
        (CONTROL, 6): {"state": "closed", "merged": True, "by": "sdlc-bot", "head": FEATURE, "base": "main"},
        (CONTROL, 7): {"state": "open", "merged": False, "head": FEATURE, "base": "main"},
        (CONTROL, 31): {
            "state": "closed",
            "merged": True,
            "by": "grace",
            "head": "agentic-sdlc/bug/fp-5xx",
            "base": "main",
        },
        (CONTROL, 32): {
            "state": "closed",
            "merged": True,
            "by": "sdlc-bot",
            "head": "agentic-sdlc/bug/fp-x",
            "base": "main",
        },
        (CONTROL, 33): {"state": "open", "merged": False, "head": "agentic-sdlc/incident/fp-y", "base": "main"},
        ("org/payments", 11): {"state": "open", "merged": False, "head": FEATURE, "base": "main"},
        ("org/payments", 12): {"state": "closed", "merged": False, "head": "fix/x", "base": "main"},
    }

    def __init__(self):
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        path = request.url.path
        if path.startswith(f"/repos/{CONTROL}/contents/features/{ID}"):
            names = ["feature.md", "design.md", "plan-payments.md", "plan-ledger.md", "links.yaml"]
            return httpx.Response(200, json=[{"name": n, "path": f"features/{ID}/{n}", "type": "file"} for n in names])
        repo, _, number = path.removeprefix("/repos/").rpartition("/pulls/")
        found = self.PRS.get((repo, int(number))) if number.isdigit() else None
        if not found:
            return httpx.Response(404, json={})
        return httpx.Response(
            200,
            json={
                "number": int(number),
                "state": found["state"],
                "merged": found["merged"],
                "merged_by": {"login": found["by"]} if found.get("by") else None,
                "merge_commit_sha": f"m{number}" if found["merged"] else "test-merge",
                "base": {"ref": found["base"]},
                "head": {"ref": found["head"], "sha": f"h{number}"},
                "title": "[agentic-sdlc] Refunds",
            },
        )


@pytest.fixture
def env(tmp_path):
    source = DirSource(tmp_path / "config")
    doc = make_bundle("test", CONFIG)
    source.write(f"bundles/{doc['version']}.json", json.dumps(doc).encode())
    source.write("active.json", json.dumps(make_pointer(doc["version"], "tester", None)).encode())
    settings = Settings(
        env="test",
        config_source=str(tmp_path / "config"),
        public_url=PUBLIC_URL,
        events_dir=tmp_path / "events",
        runner_job="projects/p/locations/r/jobs/sdlc-test-event-runner",
        max_runs_per_team=3,
        agent_urls={"ci_workflow_agent": "https://agent.example.test/v1/engine"},
        config_refresh_seconds=0,
        secrets={
            "WEBHOOK_SECRET_GITHUB": SECRET,
            "SYSTEM_TOKEN_GITHUB": PAT,
            "WEBHOOK_SECRET_GOOGLE_CLOUD": CLOUD_SECRET,
        },
    )
    queue, runner, github = FakeQueue(), FakeRunner(), FakeGitHub()
    gateway = create_gateway(
        settings, queue=queue, runner=runner, tokens=GoogleTokens(verify_id_token=verify_locally, clock=lambda: NOW)
    )
    gateway.provider_client = httpx.Client(transport=httpx.MockTransport(github))
    gateway.config.load()
    with TestClient(create_app(gateway=gateway)) as client:
        yield client, queue, runner, gateway, github


def post(client, payload, **kw):
    body, headers = signed(payload, **kw)
    return client.post("/webhooks/github", content=body, headers=headers)


def test_healthz(env):
    client, *_ = env
    assert client.get("/healthz").json()["service"] == SERVICE


def test_an_unsigned_or_wrongly_signed_delivery_is_refused_before_anything_else(env, caplog):
    client, queue, *_ = env
    body, headers = signed(pr_event(), secret="wrong")
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        assert client.post("/webhooks/github", content=body, headers=headers).status_code == 401
        unsigned = {k: v for k, v in headers.items() if k != "X-Hub-Signature-256"}
        assert client.post("/webhooks/github", content=body, headers=unsigned).status_code == 401
    assert not queue.tasks
    assert [getattr(r, "reason", None) for r in caplog.records if getattr(r, "reason", None)] == ["bad_signature"] * 2
    assert SECRET not in " ".join(json.dumps(r.__dict__, default=str) for r in caplog.records)


def test_a_merged_feature_starts_one_implementation_per_planned_repository_once(env, caplog):
    client, queue, _, _, github = env
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        response = post(client, pr_event(), delivery="d-1")
    assert response.status_code == 202 and response.json()["runs"] == 2
    jobs = queue.jobs("ci_implement")
    assert sorted(j["inputs"]["repo"] for j in jobs) == ["org/ledger", "org/payments"]  # org/docs has no plan
    assert all(j["inputs"]["control_id"] == ID and j["minutes"] == 20 for j in jobs)
    assert jobs[0]["event"]["subject"] == f"{CONTROL}#5" and jobs[0]["event"]["actor"] == "grace"
    listing = next(r for r in github.seen if "/contents/" in r.url.path)
    assert listing.url.params["ref"] == "m5" and listing.headers["authorization"] == f"Bearer {PAT}"
    again = post(client, pr_event(), delivery="d-1")
    assert again.status_code == 200 and again.json()["duplicate"] is True and len(queue.tasks) == 2
    other = post(client, pr_event(), delivery="d-2")  # a new delivery of the same merge starts nothing new
    assert other.status_code == 202 and len(queue.tasks) == 2


def test_a_pull_request_opened_anywhere_in_the_team_starts_both_reviews(env):
    client, queue, *_ = env
    post(client, pr_event(repo="org/payments", merged=False, action="opened", number=11), delivery="d-3")
    jobs = queue.jobs()
    assert sorted(j["subscription"] for j in jobs) == ["ci_quality_review", "ci_security_review"]
    assert jobs[0]["inputs"] == {"control_id": ID} and jobs[0]["event"]["subject"] == "org/payments#11"
    post(client, pr_event(repo="org/payments", merged=False, action="synchronize", number=11), delivery="d-4")
    assert len(queue.tasks) == 2  # the same head commit: reviewed once


@pytest.mark.parametrize(
    "payload",
    [
        pr_event(merged=False),  # closed without merging
        pr_event(head="fix/typo"),  # not a feature's branch
        pr_event(base="develop"),  # not into main
        pr_event(repo="org/risk-sdlc-control"),  # a team the system identity does not serve
        pr_event(action="edited"),
    ],
)
def test_events_no_subscription_matches_are_ignored_and_audited(env, payload, caplog):
    client, queue, *_ = env
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        response = post(client, payload, delivery="d-5")
    assert response.status_code == 202 and response.json() == {"matched": 0} and not queue.tasks
    assert [r.getMessage() for r in caplog.records if r.name == AUDIT_LOGGER] == ["event.ignored"]


def test_triage_reads_only_metadata_and_names_runs_by_facts():
    merged = Event("github", "pull_request", "d", "closed", CONTROL.upper(), True, "main", FEATURE, number=5,
                   merge_commit="m5")  # fmt: skip
    (found,) = matches(CONFIG, merged)
    assert (found.subscription_id, found.team, found.inputs) == ("ci_implement", "payments", {"control_id": ID})
    same = Event("github", "pull_request", "other-delivery", "closed", CONTROL, True, "main", FEATURE, number=5,
                 merge_commit="m5")  # fmt: skip
    assert run_name(merged, "ci_implement", {"repo": "org/a"}) == run_name(same, "ci_implement", {"repo": "org/a"})
    assert run_name(merged, "ci_implement", {"repo": "org/a"}) != run_name(merged, "ci_implement", {"repo": "org/b"})
    feedback = run_name(merged, "ci_implement", {"repo": "org/a", "feedback": "rename it"})
    assert feedback != run_name(merged, "ci_implement", {"repo": "org/a"})
    before = run_name(merged, "ci_implement", {"repo": "org/a", "feedback": "rename it"})
    revision = run_name(merged, "ci_implement", {"repo": "org/a", "revision": "rv-1"})
    assert before == feedback and revision not in (feedback, run_name(merged, "ci_implement", {"repo": "org/a"}))
    assert revision != run_name(merged, "ci_implement", {"repo": "org/a", "revision": "rv-2"})  # DEC-0021
    asked = {"skill": "implement", "repository": "org/ctl", "number": 5, "repo": "org/a", "revision": "rv-1"}
    assert check_request(asked)[3] == {"repo": "org/a", "revision": "rv-1"}
    with pytest.raises(Refused):
        check_request({**asked, "revision": "../x"})
    assert check_request({**asked, "skill": "review"})[3] == {}  # only an implementation is revised
    off = {**CONFIG, "subscriptions": {k: {**v, "enabled": False} for k, v in CONFIG["subscriptions"].items()}}
    assert matches(off, merged) == []


def run_as_job(gateway, job):
    """What one execution of the event runner does with a run the gateway handed over."""
    name = f"jobs/{job['run_id'].replace(':', '-')}.json"
    asyncio.run(gateway.store.write(name, job))
    return asyncio.run(run_job(gateway, name))


def test_an_execution_of_the_event_runner_follows_its_run_and_ends_its_entry(env, caplog):
    client, queue, runner, gateway, _ = env
    post(client, pr_event(repo="org/payments", merged=False, action="opened", number=11), delivery="d-6")
    job = queue.jobs("ci_security_review")[0]
    assert client.post("/run", json=job).status_code in (404, 405)  # no endpoint starts runs any more
    assert asyncio.run(gateway.in_progress("payments")) == 2
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        assert run_as_job(gateway, job) == 0
    assert runner.jobs == [job] and asyncio.run(gateway.in_progress("payments")) == 1
    finished = next(r for r in caplog.records if r.getMessage() == "run.finished")
    assert finished.delivery_id == "d-6" and finished.subscription == "ci_security_review"
    assert run_as_job(gateway, {**job, "team": "risk"}) == 0 and len(runner.jobs) == 1  # no longer declared: skipped
    assert asyncio.run(run_job(gateway, "../claims/x.json")) == 2 and asyncio.run(run_job(gateway, "jobs/no.json")) == 2
    runner.result, runner.status = {}, "failed"
    assert run_as_job(gateway, {**job, "run_id": "ci_security_review:x"}) == 1  # the job retries a failed run


def test_a_team_with_its_most_runs_in_progress_starts_no_more(env):
    client, queue, *_ = env
    post(client, pr_event(repo="org/payments", merged=False, action="opened", number=11), delivery="d-9")
    assert len(queue.tasks) == 2
    busy = post(client, pr_event(repo=CONTROL, merged=True), delivery="d-10")  # two more would make four
    assert busy.status_code == 429 and busy.json()["error"] == "busy"
    task = task_of(ask(client, skill="implement", repository=CONTROL, number=5))
    assert task["status"]["state"] == "TASK_STATE_REJECTED"
    assert task["status"]["message"]["parts"][0]["text"].startswith("busy:")


def test_a_run_that_could_not_start_is_not_claimed(env):
    client, queue, _, gateway, _ = env

    async def broken(name, job):
        raise httpx.ConnectError("Cloud Run did not answer")

    queue.enqueue = broken
    response = post(client, pr_event(repo="org/payments", merged=False, action="opened", number=11), delivery="d-11")
    assert response.status_code == 503
    assert asyncio.run(gateway.in_progress("payments")) == 0
    del queue.enqueue
    again = post(client, pr_event(repo="org/payments", merged=False, action="opened", number=11), delivery="d-11")
    assert again.status_code == 202 and len(queue.tasks) == 2  # the redelivery starts them


def test_an_implementation_that_opened_a_pull_request_is_followed_by_its_reviews(env):
    client, queue, runner, gateway, _ = env
    post(client, pr_event(), delivery="d-7")
    job = next(j for j in queue.jobs("ci_implement") if j["inputs"]["repo"] == "org/payments")
    runner.result = {"status": "done", "repo": "org/payments", "pull_request": {"pull_request": 11}}
    run_as_job(gateway, job)
    reviews = queue.jobs("ci_security_review") + queue.jobs("ci_quality_review")
    assert len(reviews) == 2 and reviews[0]["event"]["subject"] == "org/payments#11"
    assert reviews[0]["event"]["after_run"] == job["run_id"]
    runner.result = {"status": "blocked", "repo": "org/payments", "reason": "x"}
    run_as_job(gateway, next(j for j in queue.jobs("ci_implement") if j["inputs"]["repo"] == "org/ledger"))
    assert len(queue.jobs("ci_security_review")) == 1  # nothing opened: nothing to review


class FakeEngine:
    """Agent Runtime's :query and :streamQuery, faked; the stream ends with the workflow's output."""

    def __init__(self):
        self.sessions, self.queries = 0, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.queries.append(body)
        if request.url.path.endswith(":query"):
            self.sessions += 1
            assert body["input"]["state"]["sdlc_team"] == "payments"
            return httpx.Response(200, json={"output": {"id": f"s-{self.sessions}"}})
        output = {"status": "done", "repo": "org/payments", "pull_request": {"pull_request": 11}, "secret": "x" * 9}
        last = json.dumps({"author": "ci_workflow_agent", "output": output})
        lines = f'data: {{"author": "implementer", "content": {{}}}}\n\ndata: {last}\n'
        return httpx.Response(200, text=lines)


def test_the_runner_creates_the_session_once_keeps_the_result_and_a_retry_continues_it(tmp_path):
    engine = FakeEngine()
    store = DirStore(tmp_path)
    client = httpx.AsyncClient(transport=httpx.MockTransport(engine))
    runner = Runner("https://agent.test/v1/e", store, None, client, settle_seconds=0, retry_seconds=())
    job = {
        "subscription": "ci_implement",
        "workflow": "implement",
        "team": "payments",
        "inputs": {"control_id": ID, "repo": "org/payments"},
        "run_id": "ci_implement:abc",
        "minutes": 1,
        "event": {"delivery_id": "d-8", "event_source": "github"},
    }
    first = asyncio.run(runner.run(job))
    second = asyncio.run(runner.run(job))
    assert first["status"] == "done" and first["session_id"] == "s-1" and second["session_id"] == "s-1"
    assert engine.sessions == 1
    messages = [json.loads(q["input"]["message"]) for q in engine.queries if "message" in q["input"]]
    assert [m["resumed"] for m in messages] == [False, True]
    record = asyncio.run(store.read(record_of("ci_implement:abc")))
    assert record["status"] == "done" and record["result"] == {
        "status": "done",
        "repo": "org/payments",
        "pull_request": {"pull_request": 11},
    }  # only the kept keys


CUT = 'data: {"author": "ci_workflow_agent", "output": {"repo": "org/payments"}}' + chr(10)  # a step, no result


def cut_job(run: str) -> dict:
    return {"subscription": "ci_implement", "workflow": "implement", "team": "payments", "inputs": {}, "minutes": 1,
            "run_id": run, "event": {"delivery_id": "d-9", "event_source": "github"}}  # fmt: skip


def test_a_stream_cut_off_or_a_refused_session_is_tried_again_within_the_run(tmp_path):
    engine, refused, cut = FakeEngine(), {"n": 0}, {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(":query") and refused["n"] == 0:
            refused["n"] += 1
            return httpx.Response(400, json={"error": "403 PERMISSION_DENIED aiplatform.sessions.create"})
        if request.url.path.endswith(":streamQuery") and cut["n"] < 2:
            cut["n"] += 1
            engine.queries.append(json.loads(request.content))
            return httpx.Response(200, text=CUT) if cut["n"] == 1 else httpx.Response(500)
        return engine(request)

    store = DirStore(tmp_path)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    runner = Runner("https://agent.test/v1/e", store, None, client, settle_seconds=0, retry_seconds=(0, 0, 0))
    done = asyncio.run(runner.run(cut_job("ci_implement:cut")))
    assert done["status"] == "done" and done["session_id"] == "s-1" and engine.sessions == 1
    messages = [json.loads(q["input"]["message"]) for q in engine.queries if "message" in q["input"]]
    assert [m["resumed"] for m in messages] == [False, True, True]  # cut off, refused (500), then the result


def test_a_run_that_never_gives_a_result_fails_the_execution_so_the_job_retries_it(tmp_path):
    engine = FakeEngine()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(":streamQuery"):
            return httpx.Response(200, text=CUT)
        return engine(request)

    store = DirStore(tmp_path)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    runner = Runner("https://agent.test/v1/e", store, None, client, settle_seconds=0, retry_seconds=(0, 0))
    with pytest.raises(RuntimeError, match="without the workflow's result"):
        asyncio.run(runner.run(cut_job("ci_implement:never")))
    record = asyncio.run(store.read(record_of("ci_implement:never")))
    assert record["status"] == "failed" and record["result"]["code"] == "no_result" and record["session_id"] == "s-1"


def test_deliveries_are_claimed_once_in_the_bucket():
    seen = []

    def gcs(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(412) if len(seen) > 1 else httpx.Response(200, json={})

    creds = type("C", (), {"valid": True, "token": "t"})()
    store = GcsStore("bucket", httpx.AsyncClient(transport=httpx.MockTransport(gcs)), creds)
    assert asyncio.run(store.claim("deliveries/github/d-1.json", {})) is True
    assert asyncio.run(store.claim("deliveries/github/d-1.json", {})) is False
    assert (
        seen[0].url.params["ifGenerationMatch"] == "0"
        and seen[0].url.params["name"] == "events/deliveries/github/d-1.json"
    )
    with pytest.raises(ValueError):
        asyncio.run(store.claim("../x", {}))


def test_a_run_is_handed_to_an_execution_of_the_event_runner(tmp_path):
    seen = []

    def run_api(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"name": "operations/1"})

    store = DirStore(tmp_path)
    creds = Credentials(type("C", (), {"valid": True, "token": "t"})())
    job = "projects/p/locations/r/jobs/sdlc-dev-event-runner"
    queue = JobQueue(job, store, creds, httpx.AsyncClient(transport=httpx.MockTransport(run_api)))
    assert asyncio.run(queue.enqueue("ci_implement-abc-task", {"a": 1})) is True
    assert seen[0].url == f"https://run.googleapis.com/v2/{job}:run"
    assert seen[0].headers["authorization"] == "Bearer t"
    override = json.loads(seen[0].content)["overrides"]["containerOverrides"][0]["env"]
    assert override == [{"name": "RUN_JOB", "value": "jobs/ci_implement-abc-task.json"}]
    assert asyncio.run(store.read("jobs/ci_implement-abc-task.json")) == {"a": 1}


def test_settings_fail_closed():
    base = {"CONFIG_SOURCE": "gs://c", "PUBLIC_URL": PUBLIC_URL, "AGENT_URL": "https://a"}
    with pytest.raises(SystemExit):
        Settings.from_env({**base, "SDLC_ENV": "dev", "EVENTS_DIR": "/tmp/e"})  # a folder only locally
    with pytest.raises(SystemExit):
        Settings.from_env({**base, "SDLC_ENV": "dev", "EVENTS_BUCKET": "b"})  # no runner job
    with pytest.raises(SystemExit):
        Settings.from_env({**base, "SDLC_ENV": "dev", "EVENTS_BUCKET": "b", "TASKS_MODE": "inline"})
    ok = Settings.from_env(
        {
            **base,
            "SDLC_ENV": "dev",
            "EVENTS_BUCKET": "b",
            "RUNNER_JOB": "projects/p/locations/r/jobs/sdlc-dev-event-runner",
            "WEBHOOK_SECRET_GITHUB": SECRET,
        }
    )
    assert ok.webhook_secret("github") == SECRET.encode() and SECRET not in repr(ok) and ok.max_runs_per_team == 5


# Simulated events (FR-TRIG-006, DEC-0016) -------------------------------------------------------------------------


def as_user(email: str = "ada@example.test", caller: str = UI, aud: str = PUBLIC_URL, **extra) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {id_token(email=caller, aud=aud)}",
        "X-SDLC-User-Id": "u" + str(sum(map(ord, email))),
        "X-SDLC-User-Email": email,
        **extra,
    }


def simulate(client, number=5, team="payments", subscription="ci_implement", headers=None, **form):
    body = {"team": team, "subscription": subscription, "repository": CONTROL, "number": number}
    return client.post("/simulate", json={**body, **form}, headers=headers or as_user())


def test_each_review_of_an_open_pull_request_can_be_simulated_once(env):
    client, queue, *_ = env
    security = simulate(client, number=11, subscription="ci_security_review", repository="org/payments")
    quality = simulate(client, number=11, subscription="ci_quality_review", repository="org/payments")
    assert security.status_code == 202 and quality.status_code == 202, quality.text
    assert len(queue.jobs("ci_security_review")) == 1 and len(queue.jobs("ci_quality_review")) == 1
    again = simulate(client, number=11, subscription="ci_quality_review", repository="org/payments")
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert len(queue.jobs("ci_quality_review")) == 1


def test_the_events_page_offers_only_the_teams_simulation_allows_and_the_user_is_in(env):
    client, *_ = env
    offered = client.get("/simulate", headers=as_user()).json()
    assert offered["enabled"] is True and [t["team"] for t in offered["teams"]] == ["payments"]
    implement = next(s for s in offered["teams"][0]["subscriptions"] if s["id"] == "ci_implement")
    assert implement["subject"] == "pull_request" and implement["repositories"] == [CONTROL]
    review = next(s for s in offered["teams"][0]["subscriptions"] if s["id"] == "ci_security_review")
    assert review["repositories"] == [CONTROL, "org/payments", "org/ledger", "org/docs"]
    assert client.get("/simulate", headers=as_user("eve@example.test")).json() == {"enabled": False, "teams": []}


def test_a_simulated_merge_starts_the_runs_from_the_providers_facts_once(env, caplog):
    client, queue, _, _, github = env
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        first = simulate(client, number=5, merged=False, base_branch="develop")  # what the form claims is ignored
    assert first.status_code == 202, first.text
    jobs = queue.jobs("ci_implement")
    assert len(jobs) == 2 and jobs[0]["event"]["simulated"] is True and jobs[0]["event"]["actor"] == "grace"
    assert jobs[0]["event"]["delivery_id"].startswith("sim-")
    assert github.seen[0].headers["authorization"] == f"Bearer {PAT}"
    again = simulate(client, number=5)
    assert again.status_code == 200 and again.json()["duplicate"] is True and len(queue.tasks) == 2
    logged = " ".join(json.dumps(r.__dict__, default=str) for r in caplog.records)
    assert "event.simulated" in logged and PAT not in logged and "ada@example.test" not in logged


def test_a_simulation_that_the_facts_do_not_support_starts_nothing(env):
    client, queue, *_ = env
    still_open = simulate(client, number=7)
    assert still_open.status_code == 409 and "still open" in still_open.json()["message"]
    assert simulate(client, number=99).status_code == 404
    other = simulate(client, repository="org/elsewhere")
    assert other.status_code == 400 and not queue.tasks


def test_only_sdlc_ui_for_a_member_of_an_allowed_team_may_simulate(env):
    client, queue, *_ = env
    assert client.post("/simulate", json={"team": "payments"}).status_code == 401
    agents = as_user(caller="agents@proj.iam.gserviceaccount.com")
    assert simulate(client, headers=agents).status_code == 401  # a system caller never speaks for a user
    assert simulate(client, headers=as_user(caller=AGENT)).status_code == 403  # user_agent requests over A2A
    assert simulate(client, headers=as_user(aud=f"{PUBLIC_URL}/run")).status_code == 401
    assert simulate(client, headers=as_user("eve@example.test")).status_code == 403  # not in payments
    assert simulate(client, team="risk").status_code == 403  # risk does not allow simulation
    assert not queue.tasks


# Runs requested over A2A (DEC-0018) ---------------------------------------------------------------------------------


def a2a(client, method, params, headers=None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return client.post("/a2a/", json=body, headers={"A2A-Version": "1.0", **(headers or as_user(caller=AGENT))})


def ask(client, headers=None, **data):
    message = {"messageId": f"m{abs(hash(json.dumps(data, sort_keys=True)))}", "role": "ROLE_USER",
               "parts": [{"data": data}]}  # fmt: skip
    return a2a(client, "SendMessage", {"message": message}, headers)


def task_of(response) -> dict:
    assert response.status_code == 200, response.text
    body = response.json()
    assert "result" in body, body
    return body["result"].get("task") or body["result"]


def test_the_requests_card_is_public_and_only_a_requester_for_a_user_gets_in(env, caplog):
    client, queue, *_ = env
    card = client.get("/a2a/.well-known/agent-card.json").json()
    assert {s["id"] for s in card["skills"]} == {"implement", "review", "confirm"}
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        assert ask(client, headers={"A2A-Version": "1.0"}, skill="review").status_code == 401
        assert ask(client, headers=as_user(), skill="review").status_code == 403  # sdlc_ui is not a requester
        unknown = as_user(caller=AGENT, **{"X-SDLC-Origin-Surface": "nowhere"})
        assert ask(client, headers=unknown, skill="review").status_code == 403
        system = as_user(caller=AGENT, **{"X-SDLC-Origin-Surface": "event_agents"})
        assert ask(client, headers=system, skill="review").status_code == 403
    reasons = [getattr(r, "reason", None) for r in caplog.records if r.getMessage() == "request.denied"]
    assert reasons == ["no_token", "not_a_requester", "unknown_origin", "unknown_origin"] and not queue.tasks


def test_a_requested_implementation_queues_the_merged_features_runs_and_asking_again_none(env, caplog):
    client, queue, *_ = env
    origin = as_user(caller=AGENT, **{"X-SDLC-Origin-Surface": "gemini_enterprise"})
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        task = task_of(ask(client, headers=origin, skill="implement", repository=CONTROL, number=5))
    assert task["status"]["state"] == "TASK_STATE_WORKING"
    jobs = queue.jobs("ci_implement")
    assert sorted(j["inputs"]["repo"] for j in jobs) == ["org/ledger", "org/payments"]
    assert jobs[0]["event"]["requested"] is True and jobs[0]["event"]["origin_surface"] == "gemini_enterprise"
    assert jobs[0]["event"]["delivery_id"].startswith("a2a-")
    again = task_of(ask(client, skill="implement", repository=CONTROL, number=5, repo="payments"))
    assert again["status"]["state"] == "TASK_STATE_WORKING" and len(queue.tasks) == 2  # the same run
    revise = task_of(ask(client, skill="implement", repository=CONTROL, number=5, repo="payments", feedback="Rename."))
    assert revise["status"]["state"] == "TASK_STATE_WORKING" and len(queue.tasks) == 3
    (feedback,) = [j for j in queue.jobs("ci_implement") if j["inputs"].get("feedback")]
    assert feedback["inputs"] == {"control_id": ID, "repo": "org/payments", "feedback": "Rename."}
    logged = " ".join(json.dumps(r.__dict__, default=str) for r in caplog.records)
    assert "event.requested" in logged and "ada@example.test" not in logged and PAT not in logged


@pytest.mark.parametrize(
    ("data", "email", "code"),
    [
        ({"skill": "implement", "repository": CONTROL, "number": 7}, "ada@example.test", "not_closed"),
        ({"skill": "implement", "repository": CONTROL, "number": 6}, "ada@example.test", "not_approved"),
        ({"skill": "implement", "repository": CONTROL, "number": 5}, "eve@example.test", "forbidden"),
        ({"skill": "review", "repository": "org/payments", "number": 12}, "ada@example.test", "not_open"),
        ({"skill": "review", "repository": "org/elsewhere", "number": 1}, "ada@example.test", "forbidden"),
        ({"skill": "deploy", "repository": CONTROL, "number": 5}, "ada@example.test", "invalid_request"),
    ],
)
def test_a_request_the_facts_or_the_teams_do_not_support_is_rejected(env, data, email, code):
    client, queue, *_ = env
    task = task_of(ask(client, headers=as_user(email, caller=AGENT), **data))
    assert task["status"]["state"] == "TASK_STATE_REJECTED" and not queue.tasks
    assert task["status"]["message"]["parts"][0]["text"].startswith(f"{code}:")


def test_a_requested_review_is_followed_until_its_runs_end_and_only_by_its_requester(env):
    client, queue, _, gateway, _ = env
    task = task_of(ask(client, skill="review", repository="org/payments", number=11))
    runs = [j["run_id"] for j in queue.jobs()]
    assert sorted(r.split(":")[0] for r in runs) == ["ci_quality_review", "ci_security_review"]
    get = lambda headers=None: task_of(a2a(client, "GetTask", {"id": task["id"]}, headers))  # noqa: E731
    assert get()["status"]["state"] == "TASK_STATE_WORKING"
    result = {"status": "done", "analysis": "security", "review": "https://gh/pr/11#review-1", "jira": "PAY-60"}
    asyncio.run(gateway.store.write(record_of(runs[0]), {"status": "done", "result": result}))
    working = get()
    assert working["status"]["state"] == "TASK_STATE_WORKING" and len(working["artifacts"]) == 1
    asyncio.run(
        gateway.store.write(record_of(runs[1]), {"status": "done", "result": {**result, "analysis": "quality"}})
    )
    done = get()
    assert done["status"]["state"] == "TASK_STATE_COMPLETED" and len(done["artifacts"]) == 2
    data = done["artifacts"][0]["parts"][0]["data"]
    assert data["jira"] == "PAY-60" and data["status"] == "done"
    other = a2a(client, "GetTask", {"id": task["id"]}, as_user("grace@example.test", caller=AGENT))
    assert "error" in other.json()  # another user's task is not found


# Google Cloud events (DEC-0030) ---------------------------------------------------------------------------------


def incident(kind="alert", state="open", action=None, service="payments-api", job=None, revision=None, execution=None,
             incident_id="0.abc", project=PROJECT, location="europe-west3"):  # fmt: skip
    labels = {"project_id": project, "location": location}
    if service:
        labels["service_name"] = service
    if job:
        labels["job_name"] = job
    if revision:
        labels["revision_name"] = revision
    if execution:
        labels["execution_name"] = execution
    policy_labels = {"sdlc_event": kind, **({"sdlc_action": action} if action else {})}
    return {
        "version": "1.2",
        "incident": {
            "incident_id": incident_id,
            "scoping_project_id": project,
            "state": state,
            "started_at": 1_800_000_000,
            "summary": "the request body of the failing call",
            "policy_name": "sdlc-dev 5xx ratio",
            "condition_name": "5xx above 5%",
            "resource": {"type": "cloud_run_revision", "labels": labels},
            "policy_user_labels": policy_labels,
        },
    }


def cloud(client, payload, password=CLOUD_SECRET):
    import base64

    auth = "Basic " + base64.b64encode(f"monitoring:{password}".encode()).decode()
    return client.post("/webhooks/google_cloud", json=payload, headers={"Authorization": auth})


def test_a_google_cloud_delivery_without_the_secret_is_refused(env, caplog):
    client, queue, *_ = env
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        assert cloud(client, incident(), password="wrong").status_code == 401
        assert client.post("/webhooks/google_cloud", json=incident()).status_code == 401
    assert not queue.tasks
    logged = " ".join(json.dumps(r.__dict__, default=str) for r in caplog.records)
    assert "bad_credentials" in logged and CLOUD_SECRET not in logged


def test_an_alert_starts_its_teams_triage_once_and_its_close_nothing_undeclared(env, caplog):
    client, queue, *_ = env
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        first = cloud(client, incident())
        again = cloud(client, incident())  # Monitoring redelivers
    assert first.status_code == 202 and first.json()["runs"] == 1
    assert again.json().get("duplicate") is True
    (job,) = queue.jobs("ops_alert_triage")
    assert job["team"] == "payments" and job["agent"] == "operations_agent" and job["minutes"] == 10
    assert job["inputs"]["service"] == "payments-api" and job["inputs"]["incident_id"] == "0.abc"
    assert job["event"]["subject"] == f"{PROJECT}/service/payments-api/incident/0.abc"
    assert "not_before" not in job
    logged = " ".join(json.dumps(r.__dict__, default=str) for r in caplog.records)
    assert "request body of the failing call" not in logged  # the summary is not kept
    # Closing it matches no subscription here (ops_alert_closed is not declared in this test's configuration).
    assert cloud(client, incident(state="closed")).json() == {"matched": 0}


@pytest.mark.parametrize(
    "payload",
    [
        incident(service="risk-api"),  # risk is not a team the system identity acts for
        incident(service="unknown-api"),
        incident(project="other-project"),
        incident(location="us-central1"),
        {**incident(), "incident": {**incident()["incident"], "policy_user_labels": {}}},  # not a platform policy
        incident(kind="deployment", action="deleted", revision="payments-api-00002-abc"),
        {"no": "incident"},
    ],
)
def test_an_incident_the_platform_does_not_declare_is_acknowledged_and_ignored(env, payload):
    client, queue, *_ = env
    response = cloud(client, payload)
    assert response.status_code == 202 and response.json() == {"matched": 0} and not queue.tasks


def test_a_ready_revision_waits_its_delay_and_a_failed_job_runs_at_once(env, monkeypatch):
    client, queue, runner, gateway, _ = env
    ready = incident(
        kind="deployment", action="ready", service=None, revision="payments-api-00007-xyz", incident_id="0.r1"
    )
    # As Monitoring sends a log-based alert on a revision: configuration_name (the service), no service_name.
    ready["incident"]["resource"]["labels"]["configuration_name"] = "payments-api"
    assert cloud(client, ready).json()["runs"] == 1
    # Another incident for the same revision is the same delivery: it starts nothing more.
    again = incident(kind="deployment", action="ready", revision="payments-api-00007-xyz", incident_id="0.r2")
    assert cloud(client, again).json().get("duplicate") is True and len(queue.jobs("ops_deployment_check")) == 1
    (job,) = queue.jobs("ops_deployment_check")
    assert job["inputs"]["revision"] == "payments-api-00007-xyz"
    assert job["event"]["subject"] == f"{PROJECT}/service/payments-api/revision/payments-api-00007-xyz"
    assert 14 * 60 < job["not_before"] - __import__("time").time() <= 15 * 60

    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr("event_gateway.asyncio.sleep", sleep)
    assert asyncio.run(gateway.start(job))["status"] == "done"
    assert len(slept) == 1 and 14 * 60 < slept[0] <= 15 * 60 and runner.jobs == [job]

    failed = incident(kind="job_execution", action="failed", service=None, job="payments-settle",
                      execution="payments-settle-8k2p")  # fmt: skip
    assert cloud(client, failed).json()["runs"] == 1
    (run,) = queue.jobs("ops_job_failure")
    assert run["inputs"]["job"] == "payments-settle" and run["inputs"]["execution"] == "payments-settle-8k2p"
    asyncio.run(gateway.start(run))
    assert len(slept) == 1


def test_a_run_of_an_agent_without_an_engine_is_skipped(env, caplog):
    client, queue, runner, gateway, _ = env
    runner.agents = {"ci_workflow_agent"}
    cloud(client, incident())
    (job,) = queue.jobs("ops_alert_triage")
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        assert asyncio.run(gateway.start(job)) == {"status": "skipped"}
    assert not runner.jobs and "no_engine" in " ".join(str(getattr(r, "reason", "")) for r in caplog.records)


def test_each_agent_runs_on_its_own_engine():
    from event_gateway.settings import agent_urls

    urls = agent_urls("operations_agent=https://ops.example.test/e/2/", "https://ci.example.test/e/1")
    assert urls == {
        "operations_agent": "https://ops.example.test/e/2",
        "ci_workflow_agent": "https://ci.example.test/e/1",
    }
    with pytest.raises(SystemExit):
        agent_urls("nobody=https://x.test")
    with pytest.raises(SystemExit):
        agent_urls("operations_agent")
    runner = Runner(urls, DirStore.__new__(DirStore), None)
    assert runner._url({"agent": "operations_agent"}) == "https://ops.example.test/e/2"
    assert runner._url({"agent": "ci_workflow_agent"}) == "https://ci.example.test/e/1"
    assert Runner("https://ci.example.test/e/1", None, None).agent_urls == {
        "ci_workflow_agent": "https://ci.example.test/e/1"
    }


def test_a_merged_record_is_confirmed_by_its_webhook_or_a_request_once(env):
    client, queue, *_ = env
    task = task_of(ask(client, skill="confirm", repository=CONTROL, number=31))
    assert task["status"]["state"] == "TASK_STATE_WORKING"
    (job,) = queue.jobs("ops_confirm")
    assert job["agent"] == "operations_agent" and job["workflow"] == "incident_confirm"
    assert job["inputs"] == {"kind": "bug", "fingerprint": "fp-5xx"}
    # The merge's webhook for the same pull request starts nothing more.
    payload = pr_event(head="agentic-sdlc/bug/fp-5xx", number=31)
    assert post(client, payload, delivery="d-31").json()["runs"] == 1 and len(queue.jobs("ops_confirm")) == 1
    for number, code in ((32, "not_approved"), (33, "not_closed")):
        refused = task_of(ask(client, skill="confirm", repository=CONTROL, number=number))
        assert refused["status"]["state"] == "TASK_STATE_REJECTED"
        assert refused["status"]["message"]["parts"][0]["text"].startswith(f"{code}:")


def test_an_ignored_notification_says_why_with_label_names_only():
    from event_gateway.triage import cloud_ignored

    payload = {
        "incident": {
            "state": "open",
            "policy_user_labels": {"sdlc_event": "deployment", "sdlc_action": "ready"},
            "resource": {"type": "cloud_run_revision", "labels": {"location": "europe-west3", "secret": "s3cr3t"}},
        }
    }
    why = cloud_ignored(payload)
    assert why == {"why": "no_target", "sdlc_event": "deployment", "sdlc_action": "ready", "state": "open",
                   "resource_type": "cloud_run_revision", "labels": "resource.location,resource.secret"}  # fmt: skip
    assert "s3cr3t" not in str(why) and cloud_ignored({}) == {"why": "no_incident"}
    assert cloud_ignored({"incident": {"policy_user_labels": {}}})["why"] == "not_platform_event"
