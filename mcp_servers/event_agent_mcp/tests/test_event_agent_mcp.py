"""event_agent_mcp end to end, through HTTP: the system identity, its runs, the write gate per subscription, and the
plan and implementation chain on the feature branches (DEC-0015), against faked GitHub repositories."""

import json
import logging
import re
from pathlib import Path

import httpx
import jwt
import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric import rsa
from event_agent_mcp import SERVICE, create_app, create_platform
from event_agent_mcp.ops import GoogleCloud
from event_agent_mcp.settings import Settings
from event_agent_mcp.tools import TOOLS
from sdlc_config_store import DirSource, make_bundle, make_pointer
from sdlc_connectors.testing import FakeGitHub
from sdlc_control import with_front_matter
from sdlc_identity import GoogleTokens
from sdlc_logging import AUDIT_LOGGER
from starlette.testclient import TestClient

NOW = 1_800_000_000
PROTOCOL = "2026-07-28"
PUBLIC_URL = "http://testserver"
EVENT_ACCOUNT = "event-agents@proj.iam.gserviceaccount.com"
AGENT_ACCOUNT = "user-agent@proj.iam.gserviceaccount.com"
SYSTEM_TOKEN = "ghp_system-token-never-logged"
ID = "F-20261126-refunds"
FEATURE = f"agentic-sdlc/feature/{ID}"
MERGED = 12  # the feature's pull request into main
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
CONFIG = {
    "tool_groups": {
        "repositories": {"description": "-", "tools": ["repo_list", "repo_read_file", "repo_pull_requests"]},
        "ci_read": {"description": "-", "tools": ["feature_status", "control_read_file"]},
        "ci_write": {
            "description": "-",
            "tools": ["implementation_open_pull_request", "pull_request_comment"],
        },
        "code_workspace": {"description": "-", "tools": ["workspace_run"]},
        "ci_review_read": {
            "description": "-",
            "tools": ["pull_request_files", "pull_request_checks", "jira_read_issue"],
        },
        "ci_review_write": {"description": "-", "tools": ["pull_request_review", "finding_task"]},
        "ops_read": {
            "description": "-",
            "tools": ["ops_logs", "ops_metrics", "ops_traces", "ops_revisions", "ops_executions"],
        },
        "ops_write": {"description": "-", "tools": ["incident_record", "incident_jira", "commit_comment"]},
    },
    "surfaces": {
        "event_agents": {
            "description": "-",
            "system": True,
            "tool_groups": [
                "repositories",
                "ci_read",
                "ci_write",
                "code_workspace",
                "ci_review_read",
                "ci_review_write",
                "ops_read",
                "ops_write",
            ],
        },
        "user_agent": {"description": "-", "tool_groups": ["repositories"]},
    },
    "teams": {
        "payments": {
            "name": "Payments",
            "description": "-",
            "roles": ["member"],
            "reviews": {
                "security": {"jira_min_severity": "major"},
                "quality": {"jira_min_severity": "blocker", "max_minor_comments": 5},
            },
        }
    },
    "user_groups": {},
    "grants": [{"id": "everyone", "tool_groups": ["repositories"], "to": {"everyone": True}}],
    "providers": {
        "github": {"name": "GitHub", "system": "github", "edition": "cloud", "base_url": "https://api.github.com"},
        "jira_cloud": {"name": "Jira Cloud", "system": "jira", "edition": "cloud"},
    },
    "sources": {},
    "identity": {
        "mode": "caller_token",
        "allowed_domains": ["example.test"],
        "callers": {"event_agents": [EVENT_ACCOUNT], "user_agent": [AGENT_ACCOUNT]},
        "clients": {},
    },
    "members": {},
    "blocked": [],
    "system": {
        "tool_groups": [
            "repositories",
            "ci_read",
            "ci_write",
            "code_workspace",
            "ci_review_read",
            "ci_review_write",
            "ops_read",
            "ops_write",
        ],
        "sources": [],
        "teams": ["payments"],
        "machine_users": {"github": "sdlc-bot", "jira_cloud": "sdlc-bot@example.test"},
    },
    "subscriptions": {
        "ci_comment": {
            "description": "-",
            "agent": "ci_workflow_agent",
            "workflow": "comment",
            "enabled": True,
            "writes": ["pull_request_comment"],
            "limits": {},
        },
        "ci_implement": {
            "description": "-",
            "agent": "ci_workflow_agent",
            "workflow": "implement",
            "enabled": True,
            "writes": ["implementation_open_pull_request", "pull_request_comment", "workspace_run"],
            "limits": {"workspace_runs": 2},
        },
        "ci_security_review": {
            "description": "-",
            "agent": "ci_workflow_agent",
            "workflow": "security_review",
            "enabled": True,
            "writes": ["pull_request_review", "finding_task"],
            "limits": {},
        },
        "ci_quality_review": {
            "description": "-",
            "agent": "ci_workflow_agent",
            "workflow": "quality_review",
            "enabled": True,
            "writes": ["pull_request_review", "finding_task"],
            "limits": {},
        },
        "ops_alert_triage": {
            "description": "-",
            "agent": "operations_agent",
            "workflow": "alert_triage",
            "enabled": True,
            "writes": ["incident_record", "incident_jira"],
        },
        "ops_deployment_check": {
            "description": "-",
            "agent": "operations_agent",
            "workflow": "deployment_check",
            "enabled": True,
            "writes": ["commit_comment", "incident_record", "incident_jira"],
        },
        "ops_confirm": {
            "description": "-",
            "agent": "operations_agent",
            "workflow": "incident_confirm",
            "enabled": True,
            "writes": ["incident_jira", "incident_record"],
        },
        "off": {
            "description": "-",
            "agent": "ci_workflow_agent",
            "workflow": "plan",
            "enabled": False,
            "writes": ["x"],
        },
    },
    "team_systems": {
        "payments": {
            "jira": [
                {
                    "provider": "jira_cloud",
                    "base_url": "https://pay.atlassian.net",
                    "project": "PAY",
                    "default": True,
                    "issue_types": {"incident": "Task", "bug": "Bug"},
                }
            ],
            "google_cloud": [
                {
                    "project": "proj-dev",
                    "region": "europe-west3",
                    "services": ["payments-api"],
                    "jobs": ["payments-settle"],
                    "source_repo": "org/payments",
                }
            ],
            "confluence": [],
            "repositories": [
                {
                    "provider": "github",
                    "repo": "org/payments",
                    "default": True,
                    "default_branch": "main",
                    "workspace": {
                        "test": ["pytest -q"],
                        "lock": {"when": ["pyproject.toml"], "run": ["uv lock"], "files": ["uv.lock"]},
                    },
                }
            ],
            "control_repo": {
                "provider": "github",
                "repo": "org/payments-sdlc-control",
                "branch": "main",
                "system_accounts": ["sdlc-bot"],
            },
        }
    },
}


def caller_token(account: str, aud: str = PUBLIC_URL) -> str:
    claims = {"iss": "https://accounts.google.com", "aud": aud, "sub": "9" + str(len(account)), "email": account}
    return jwt.encode({**claims, "email_verified": True, "exp": NOW + 3600}, KEY, algorithm="RS256")


def verify_locally(token: str) -> dict:
    return jwt.decode(token, KEY.public_key(), algorithms=["RS256"], options={"verify_aud": False, "verify_exp": False})


def run_headers(subscription: str = "ci_implement", team: str = "payments", run_id: str = "run-1") -> dict[str, str]:
    return {
        "Authorization": f"Bearer {caller_token(EVENT_ACCOUNT)}",
        "X-SDLC-Team": team,
        "X-SDLC-Subscription": subscription,
        "X-SDLC-Run-Id": run_id,
        "X-SDLC-Event-Source": "github",
        "X-SDLC-Event-Type": "pull_request.closed",
        "X-SDLC-Event-Delivery": "d-123",
        "X-SDLC-Event-Subject": "org/payments-sdlc-control#5",
    }


SYSTEMS: dict = {}


class FakeJira:
    """The team's Jira project as the system account reaches it: issues created, updated and linked."""

    def __init__(self):
        self.issues: dict[str, dict] = {"PAY-2": {"summary": "As a payer, I want a refund", "type": "Sub-task"}}
        self.links: list[tuple[str, str]] = []
        self.web: list[tuple[str, str]] = []
        self.auth: list[str] = []
        self.comments: dict[str, list] = {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.auth.append(request.headers.get("authorization", ""))
        path, method = request.url.path.removeprefix("/rest/api/3"), request.method
        if method == "POST" and path == "/search/jql":
            label = re.search(r'labels = "([^"]+)"', json.loads(request.content)["jql"])
            found = [
                {"key": k, "fields": {"summary": i["summary"], "issuetype": {"name": i["type"]}}}
                for k, i in self.issues.items()
                if label and label.group(1) in (i.get("fields") or {}).get("labels", ())
            ]
            return httpx.Response(200, json={"issues": found})
        if method == "POST" and path.endswith("/comment"):
            self.comments.setdefault(path.split("/")[2], []).append(json.loads(request.content)["body"])
            return httpx.Response(201, json={"id": "c1"})
        if method == "POST" and path == "/issue":
            fields = json.loads(request.content)["fields"]
            key = f"PAY-{50 + len(self.issues)}"
            self.issues[key] = {"summary": fields["summary"], "type": fields["issuetype"]["name"], "fields": fields}
            return httpx.Response(201, json={"key": key})
        if method == "PUT" and path.startswith("/issue/"):
            key = path.split("/")[2]
            self.issues[key] |= {"summary": json.loads(request.content)["fields"]["summary"], "updated": True}
            return httpx.Response(204)
        if method == "GET" and path.startswith("/issue/"):
            key = path.split("/")[2]
            if key not in self.issues:
                return httpx.Response(404)
            issue = self.issues[key]
            fields = {"summary": issue["summary"], "issuetype": {"name": issue["type"]}, "status": {"name": "To Do"}}
            return httpx.Response(200, json={"key": key, "fields": fields})
        if method == "POST" and path == "/issueLink":
            body = json.loads(request.content)
            self.links.append((body["outwardIssue"]["key"], body["inwardIssue"]["key"]))
            return httpx.Response(201)
        if method == "POST" and path.endswith("/remotelink"):
            self.web.append((path.split("/")[2], json.loads(request.content)["object"]["url"]))
            return httpx.Response(201, json={})
        return httpx.Response(404)


DEPLOYED = "abcdef123456"  # the commit the newest revision's image is tagged with
DIGEST = "sha256:" + "d" * 64  # that image, by digest, as Cloud Run reports it
INDEX = "sha256:" + "c" * 64  # the image index the commit tag points at
DEPLOYED_FULL = DEPLOYED + "7" * 28


class FakeCloud:
    """Cloud Logging, Cloud Monitoring and the Cloud Run Admin API for project proj-dev, as the service account reads
    them: every request is kept, so a test can see what was asked."""

    RUN = "/v2/projects/proj-dev/locations/europe-west3"

    def __init__(self):
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["authorization"] == "Bearer cloud-token"
        host, path = request.url.host, request.url.path
        if host == "logging.googleapis.com" and path == "/v2/entries:list":
            entry = {
                "timestamp": "2026-12-06T10:00:00Z",
                "severity": "ERROR",
                "logName": "projects/proj-dev/logs/run.googleapis.com%2Fstderr",
                "resource": {"labels": {"revision_name": "payments-api-00002-bad"}},
                "jsonPayload": {"message": "boom", "card_number": "4111 1111 1111 1111"},
                "httpRequest": {
                    "requestMethod": "POST",
                    "status": 500,
                    "requestUrl": "https://payments.example/refunds?token=secret",
                    "latency": "0.4s",
                },
            }
            return httpx.Response(200, json={"entries": [entry, {"textPayload": "x" * 5000, "severity": "ERROR"}]})
        if host == "monitoring.googleapis.com":
            metric = request.url.params["filter"]
            at = ["2026-12-06T10:01:00Z", "2026-12-06T10:02:00Z"]
            if "request_count" in metric:
                series = [
                    {
                        "metric": {"labels": {"response_code_class": "2xx"}},
                        "points": [
                            {"interval": {"endTime": at[0]}, "value": {"int64Value": "90"}},
                            {"interval": {"endTime": at[1]}, "value": {"int64Value": "80"}},
                        ],
                    },
                    {
                        "metric": {"labels": {"response_code_class": "5xx"}},
                        "points": [
                            {"interval": {"endTime": at[1]}, "value": {"int64Value": "20"}},
                        ],
                    },
                ]
            elif "request_latencies" in metric:
                series = [{"points": [{"interval": {"endTime": at[1]}, "value": {"doubleValue": 5300.04}}]}]
            else:
                series = [
                    {
                        "metric": {"labels": {"result": "failed"}},
                        "points": [
                            {"interval": {"endTime": at[0]}, "value": {"int64Value": "1"}},
                        ],
                    }
                ]
            return httpx.Response(200, json={"timeSeries": series})
        if host == "run.googleapis.com" and path == f"{self.RUN}/services/payments-api":
            return httpx.Response(
                200, json={"trafficStatuses": [{"revision": "payments-api-00001-good", "percent": 100}]}
            )
        if host == "run.googleapis.com" and path == f"{self.RUN}/services/payments-api/revisions":
            image = "europe-west3-docker.pkg.dev/proj-dev/r/payments-api"
            revisions = [
                {
                    "name": f"{self.RUN[4:]}/services/payments-api/revisions/payments-api-00001-good",
                    "createTime": "2026-12-05T10:00:00Z",
                    "containers": [{"image": f"{image}:0123456789ab"}],
                    "conditions": [{"type": "Ready", "state": "CONDITION_SUCCEEDED"}],
                },
                {
                    "name": f"{self.RUN[4:]}/services/payments-api/revisions/payments-api-00002-bad",
                    "createTime": "2026-12-06T10:00:00Z",
                    "containers": [{"image": f"{image}@{DIGEST}"}],  # as Cloud Run reports it
                    "conditions": [
                        {"type": "Ready", "state": "CONDITION_FAILED", "reason": "HealthCheckContainerError"}
                    ],
                },
            ]
            return httpx.Response(200, json={"revisions": revisions})
        # Docker's default build: the commit tag is on the image index, Cloud Run runs the amd64 image in it.
        package = "/v1/projects/proj-dev/locations/europe-west3/repositories/r/packages/payments-api"
        if host == "artifactregistry.googleapis.com" and path == f"{package}/tags":
            assert request.url.params["filter"].endswith(f'/packages/payments-api/versions/{DIGEST}"')
            return httpx.Response(200, json={})  # no tag on the image itself
        if host == "artifactregistry.googleapis.com" and path == f"{package}/versions":
            assert request.url.params["orderBy"] == "update_time desc" and request.url.params["view"] == "FULL"
            versions = [
                {"name": "x/versions/sha256:" + "a" * 64, "relatedTags": [{"name": "x/tags/latest"}]},
                {"name": f"x/versions/{INDEX}", "relatedTags": [{"name": f"x/tags/{DEPLOYED}"}]},
                {"name": f"x/versions/{DIGEST}"},
            ]
            return httpx.Response(200, json={"versions": versions})
        if host == "europe-west3-docker.pkg.dev" and path == f"/v2/proj-dev/r/payments-api/manifests/{INDEX}":
            assert "image.index" in request.headers["accept"]
            index = {
                "manifests": [
                    {"digest": DIGEST, "platform": {"architecture": "amd64"}},
                    {"digest": "sha256:" + "e" * 64},
                ]
            }
            return httpx.Response(200, json=index)
        if host == "run.googleapis.com" and path == f"{self.RUN}/jobs/payments-settle/executions":
            execution = {
                "name": "x/executions/payments-settle-abc12",
                "createTime": "2026-12-06T09:00:00Z",
                "taskCount": 1,
                "failedCount": 1,
                "conditions": [{"type": "Completed", "state": "CONDITION_FAILED"}],
            }
            return httpx.Response(200, json={"executions": [execution]})
        if host == "cloudtrace.googleapis.com" and path == "/v1/projects/proj-dev/traces":
            # Cloud Run's request spans: a front-end span without labels, then one span per service passed through.
            def span(name, service, version, status, start, end, parent="1"):
                labels = {"faas.name": service, "faas.version": version, "/http/method": "POST"}
                labels |= {"/http/status_code": status, "/http/url": f"https://x.run.app{name}?token=secret"}
                return {"spanId": name, "parentSpanId": parent, "name": name, "startTime": start, "endTime": end,
                        "labels": labels}  # fmt: skip

            slow = {
                "traceId": "t-slow",
                "spans": [
                    {
                        "spanId": "1",
                        "name": "/refunds",
                        "startTime": "2026-12-06T10:00:00Z",
                        "endTime": "2026-12-06T10:00:09Z",
                        "labels": {"/http/status_code": "502"},
                    },  # fmt: skip
                    span(
                        "/refunds",
                        "payments-api",
                        "payments-api-00002-bad-inst1",
                        "502",
                        "2026-12-06T10:00:00.100Z",
                        "2026-12-06T10:00:08.900Z",
                    ),  # fmt: skip
                    span(
                        "/ledger",
                        "ledger-api",
                        "ledger-api-00007-abc-inst9",
                        "504",
                        "2026-12-06T10:00:00.200Z",
                        "2026-12-06T10:00:08.700Z",
                    ),  # fmt: skip
                ],
            }
            # A trace the filter matched through another service's span only: not this service's request.
            other = {"traceId": "t-other", "spans": [span("/x", "ledger-api", "ledger-api-00007-abc-i", "500",
                     "2026-12-06T10:01:00Z", "2026-12-06T10:01:01Z")]}  # fmt: skip
            return httpx.Response(200, json={"traces": [slow, other], "nextPageToken": "more"})
        return httpx.Response(404)


class Workspace:
    """The Code Workspace, faked: applies the change set to the implementation branch of the target repository."""

    def __init__(self, target: FakeGitHub, ok: bool = True):
        self.target, self.ok, self.requests = target, ok, []

    async def run(self, request_path: Path, relative: str) -> None:
        request = json.loads(request_path.read_text(encoding="utf-8"))
        self.requests.append(request)
        tree = self.target.trees.setdefault(request["branch"], dict(self.target.trees[request["base"]]))
        for change in request["changes"]:
            if change.get("delete"):
                tree.pop(change["path"], None)
            else:
                tree[change["path"]] = change["content"]
        step = {
            "name": "test",
            "command": "pytest -q",
            "exit_code": 0 if self.ok else 1,
            "seconds": 1,
            "log_tail": "ok",
        }
        lock = request.get("lock") or {}
        touched = any(c["path"] in lock.get("when", ()) for c in request["changes"])
        result = {
            "ok": self.ok,
            "steps": [step],
            "commit": "abc123",
            "pushed": True,
            "lock_files": lock["files"] if touched else [],
        }
        (request_path.parent / "result.json").write_text(json.dumps(result), encoding="utf-8")


@pytest.fixture
def systems(monkeypatch):
    ctrl, target = FakeGitHub("/repos/org/payments-sdlc-control"), FakeGitHub("/repos/org/payments")
    jira = FakeJira()
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "pay.atlassian.net":
            return jira.handle(request)
        seen.append(request)
        for fake in (ctrl, target):
            if request.url.path.startswith(fake.BASE + "/") or request.url.path == fake.BASE:
                return fake.handle(request)
        return httpx.Response(404)

    real = httpx.Client
    monkeypatch.setattr("sdlc_connectors.base.httpx.Client", lambda **kw: real(transport=httpx.MockTransport(handle)))
    # the feature on its branch: feature, design and plan approved in chat, its Jira keys and target repositories
    approved = {"approved_by": "ada@example.test", "approved_in": "chat"}
    ctrl.trees[FEATURE] = {}
    ctrl.push(FEATURE, f"features/{ID}/feature.md", with_front_matter("# Refunds", {**approved, "summary": "Refunds"}))
    ctrl.push(FEATURE, f"features/{ID}/design.md", with_front_matter("# Design", {**approved, "kind": "design"}))
    ctrl.push(FEATURE, f"features/{ID}/plan-payments.md", with_front_matter("# Plan", {**approved, "kind": "plan"}))
    links = {
        "writes": [
            {"action": "create_in_jira", "results": {"feature": "PAY-1", "stories": ["PAY-2", "PAY-3"]}},
            {"action": "targets", "results": {"repositories": ["org/payments"]}},
        ]
    }
    ctrl.push(FEATURE, f"features/{ID}/links.yaml", yaml.safe_dump(links))
    target.trees["main"] = {"app.py": "print('hi')\n"}
    SYSTEMS["jira"] = jira
    return ctrl, target, seen


def merge_feature(ctrl: FakeGitHub, by: str = "grace") -> None:
    """A person merges the feature's pull request into main."""
    ctrl.prs[MERGED] = {"title": "[agentic-sdlc] Refunds", "head": FEATURE, "base": "main", "body": ""}
    ctrl.merge(MERGED, by=by)


@pytest.fixture
def env(tmp_path, systems):
    ctrl, target, seen = systems
    config_root = tmp_path / "config"
    source = DirSource(config_root)
    doc = make_bundle("test", CONFIG)
    source.write(f"bundles/{doc['version']}.json", json.dumps(doc).encode())
    source.write("active.json", json.dumps(make_pointer(doc["version"], "tester", None)).encode())
    settings = Settings(
        env="test",
        config_source=str(config_root),
        store_root=tmp_path / "store",
        public_url=PUBLIC_URL,
        config_refresh_seconds=0,
        tokens={"SYSTEM_TOKEN_GITHUB": SYSTEM_TOKEN, "SYSTEM_TOKEN_JIRA_CLOUD": "jira-system-token"},
    )
    workspace = Workspace(target)
    cloud = FakeCloud()
    SYSTEMS["cloud"] = cloud
    platform = create_platform(
        settings,
        tokens=GoogleTokens(verify_id_token=verify_locally, clock=lambda: NOW),
        workspace=workspace,
        cloud=GoogleCloud(token=lambda: "cloud-token", transport=httpx.MockTransport(cloud.handle)),
    )
    platform.store.load()
    with TestClient(create_app(platform=platform)) as client:
        yield client, ctrl, target, workspace, seen


def mcp(client, headers, method, params=None):
    params = dict(params or {})
    params["_meta"] = {
        "io.modelcontextprotocol/protocolVersion": PROTOCOL,
        "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    headers = {**headers, "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": PROTOCOL}
    headers["Mcp-Method"] = method
    if method == "tools/call":
        headers["Mcp-Name"] = params["name"]
    return client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers=headers)


def call(client, tool, headers=None, /, **arguments):
    response = mcp(client, headers or run_headers(), "tools/call", {"name": tool, "arguments": arguments})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    return json.loads(result["content"][0]["text"]), result.get("isError", False)


def listed(client, headers) -> set[str]:
    response = mcp(client, headers, "tools/list")
    assert response.status_code == 200, response.text
    return {t["name"] for t in response.json()["result"]["tools"]}


def test_every_tool_of_the_system_surfaces_is_served_here():
    groups = yaml.safe_load((Path(__file__).resolve().parents[3] / "config/tool_groups.yaml").read_text("utf-8"))
    surfaces = yaml.safe_load((Path(__file__).resolve().parents[3] / "config/surfaces.yaml").read_text("utf-8"))
    on_system = {g for s in surfaces["surfaces"].values() if s.get("system") for g in s["tool_groups"]}
    configured = {t for g in on_system for t in groups["tool_groups"][g]["tools"]}
    assert configured == set(TOOLS)


@pytest.mark.parametrize(
    ("change", "status", "reason"),
    [
        (lambda h: {}, 401, "no_token"),
        (lambda h: {**h, "Authorization": f"Bearer {caller_token(AGENT_ACCOUNT)}"}, 401, "not_a_system_caller"),
        (
            lambda h: {**h, "X-SDLC-User-Id": "1001", "X-SDLC-User-Email": "ada@example.test"},
            401,
            "user_on_system_surface",
        ),
        (lambda h: {**h, "Authorization": f"Bearer {caller_token(EVENT_ACCOUNT, 'https://x')}"}, 401, "wrong_audience"),
        (lambda h: {k: v for k, v in h.items() if k != "X-SDLC-Run-Id"}, 403, "no_run"),
        (lambda h: {**h, "X-SDLC-Team": "platform"}, 403, "not_a_system_team"),
        (lambda h: {**h, "X-SDLC-Subscription": "off"}, 403, "unknown_subscription"),
    ],
)
def test_only_the_system_identity_in_a_declared_run_gets_in(env, change, status, reason, caplog):
    client, *_ = env
    assert client.get("/healthz").json()["service"] == SERVICE
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        response = mcp(client, change(run_headers()), "tools/list")
    assert response.status_code == status
    assert any(getattr(r, "reason", None) == reason for r in caplog.records)


def test_a_run_sees_only_the_writes_its_subscription_declares(env):
    client, *_ = env
    reads = {"feature_status", "control_read_file", "repo_list", "repo_read_file", "repo_pull_requests"}
    reads |= {"pull_request_files", "pull_request_checks", "jira_read_issue"}
    reads |= {"ops_logs", "ops_metrics", "ops_traces", "ops_revisions", "ops_executions"}
    assert listed(client, run_headers("ci_comment")) == reads | {"pull_request_comment"}
    assert listed(client, run_headers("ci_implement")) == reads | {
        "implementation_open_pull_request",
        "pull_request_comment",
        "workspace_run",
    }
    result, error = call(
        client, "workspace_run", run_headers("ci_comment"), control_id=ID, repo="org/payments", changes=[]
    )
    assert error and result["error"] == "not_allowed"


def test_the_status_of_a_feature_with_its_targets_and_jira_keys(env):
    client, ctrl, *_ = env
    status, error = call(client, "feature_status", None, control_id=ID, include_content=True)
    assert not error, status
    design = status["artifacts"]["design"]
    assert design["approved"] and design["approved_in"] == "chat" and design["merged"] is False
    assert design["content"].strip() == "# Design"
    assert status["target_repositories"] == ["org/payments"] and status["jira_keys"] == ["PAY-1", "PAY-2", "PAY-3"]
    assert status["plans"]["org/payments"]["approved"] is True
    assert status["lockfiles"] == {"org/payments": ["uv.lock"]}
    merge_feature(ctrl)
    status, _ = call(client, "feature_status", None, control_id=ID)
    assert status["plans"]["org/payments"]["merged"] and status["plans"]["org/payments"]["merged_by"] == "grace"
    found, _ = call(client, "control_read_file", None, control_id=ID, file="design.md")
    assert found["meta"]["kind"] == "design"
    other, error = call(client, "repo_read_file", None, repo="org/elsewhere", path="a.py")
    assert error and other["error"] == "constraint_denied"


def test_nothing_is_implemented_before_a_person_merges_the_feature(env):
    client, ctrl, *_ = env
    changes = [{"path": "a.py", "content": "x"}]
    result, error = call(client, "workspace_run", None, control_id=ID, repo="org/payments", changes=changes)
    assert error and result["error"] == "not_approved"  # approved in chat only
    merge_feature(ctrl, by="sdlc-bot")  # the machine user merged it
    result, error = call(client, "workspace_run", None, control_id=ID, repo="org/payments", changes=changes)
    assert error and result["error"] == "not_approved" and "system account" in result["message"]


def test_a_merged_plan_is_built_in_the_workspace_and_opened_into_the_default_branch(env):
    client, ctrl, target, workspace, _ = env
    implement = run_headers("ci_implement", run_id="run-2")
    merge_feature(ctrl)
    early, error = call(client, "implementation_open_pull_request", implement, control_id=ID, repo="org/payments")
    assert error and early["error"] == "not_found"  # nothing pushed yet
    changes = [{"path": "refunds.py", "content": "def refund(): ...\n"}, {"path": "app.py", "delete": True}]
    built, error = call(
        client, "workspace_run", implement, control_id=ID, repo="org/payments", changes=changes, message="m"
    )
    assert not error, built
    assert built["ok"] and built["pushed"] and built["runs_left"] == 1 and built["built"] is True
    request = workspace.requests[0]
    assert request["branch"] == FEATURE and request["base"] == "main"
    assert request["clone_url"] == "https://github.com/org/payments.git" and request["commands"] == {
        "test": ["pytest -q"]
    }
    assert request["lock"]["files"] == ["uv.lock"] and built["lock_files"] == []
    assert SYSTEM_TOKEN not in json.dumps(request)  # the job has its own copy of the token
    assert target.trees[FEATURE] == {"refunds.py": "def refund(): ...\n"}

    opened, error = call(client, "implementation_open_pull_request", implement, control_id=ID, repo="org/payments")
    assert not error, opened
    pr = target.prs[opened["pull_request"]["pull_request"]]
    assert (pr["head"], pr["base"]) == (FEATURE, "main") and pr["title"] == "[agentic-sdlc] Refunds"
    assert (
        "never merges" in pr["body"] and "Jira: PAY-1 PAY-2 PAY-3" in pr["body"] and f"Control ID: {ID}" in pr["body"]
    )
    again, _ = call(client, "implementation_open_pull_request", implement, control_id=ID, repo="org/payments")
    assert again["already_open"] is True and len(target.prs) == 1
    actions = [w["action"] for w in yaml.safe_load(ctrl.file(FEATURE, f"features/{ID}/links.yaml"))["writes"]]
    assert actions[-2:] == ["workspace_push", "implementation_pull_request"]
    assert f"features/{ID}/links.yaml" not in ctrl.trees["main"] or ctrl.how.get(("main", f"features/{ID}/links.yaml"))

    call(
        client,
        "workspace_run",
        implement,
        control_id=ID,
        repo="org/payments",
        changes=[{"path": "b.py", "content": "y"}],
    )
    over, error = call(
        client, "workspace_run", implement, control_id=ID, repo="org/payments", changes=[{"path": "c", "content": ""}]
    )
    assert error and over["error"] == "limit_reached"  # ci_implement allows 2 per run


def test_a_change_set_leaves_the_lockfiles_to_the_lock_step(env):
    client, ctrl, _, workspace, _ = env
    implement = run_headers("ci_implement", run_id="run-lock")
    merge_feature(ctrl)
    own = [{"path": "pyproject.toml", "content": "x"}, {"path": "uv.lock", "content": "hand-written"}]
    refused, error = call(client, "workspace_run", implement, control_id=ID, repo="org/payments", changes=own)
    assert error and refused["error"] == "invalid_argument" and "uv.lock" in refused["message"]
    assert not workspace.requests  # refused before the Code Workspace runs
    built, error = call(client, "workspace_run", implement, control_id=ID, repo="org/payments", changes=own[:1])
    assert not error and built["lock_files"] == ["uv.lock"]


@pytest.mark.parametrize("path", ["../x", ".git/config", "/abs", "a/../../b"])
def test_changes_stay_inside_the_repository(env, path):
    client, *_ = env
    result, error = call(
        client,
        "workspace_run",
        run_headers("ci_implement"),
        control_id=ID,
        repo="org/payments",
        changes=[{"path": path, "content": ""}],
    )
    assert error and result["error"] == "invalid_argument"


def test_comments_only_on_the_features_pull_requests(env):
    client, ctrl, *_ = env
    ctrl.prs[7] = {"title": "[agentic-sdlc] Refunds", "head": FEATURE, "base": "main", "body": ""}
    done, error = call(client, "pull_request_comment", None, control_id=ID, repo="control", number=7, body="Blocked: x")
    assert not error, done
    assert ctrl.comments[7][0].startswith("Blocked: x") and "run run-1" in ctrl.comments[7][0]
    merge_feature(ctrl)
    on_merged, error = call(
        client, "pull_request_comment", None, control_id=ID, repo="control", number=MERGED, body="hi"
    )
    assert not error  # the merged feature pull request is the feature's
    other, error = call(client, "pull_request_comment", None, control_id=ID, repo="control", number=99, body="hi")
    assert error and other["error"] == "constraint_denied"


def test_calls_are_audited_with_the_event_and_no_argument_values(env, caplog):
    client, ctrl, _, _, seen = env
    ctrl.prs[7] = {"title": "[agentic-sdlc] Refunds", "head": FEATURE, "base": "main", "body": ""}
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        call(client, "pull_request_comment", None, control_id=ID, repo="control", number=7, body="SECRET COMMENT TEXT")
    record = next(r for r in caplog.records if getattr(r, "tool", None) == "pull_request_comment")
    assert (record.delivery_id, record.subscription, record.team, record.outcome) == (
        "d-123",
        "ci_implement",
        "payments",
        "ok",
    )
    assert record.caller == EVENT_ACCOUNT
    logged = " ".join(r.getMessage() + json.dumps(r.__dict__, default=str) for r in caplog.records)
    assert "SECRET COMMENT TEXT" not in logged and SYSTEM_TOKEN not in logged
    assert all(r.headers["authorization"] == f"Bearer {SYSTEM_TOKEN}" for r in seen)  # the machine user's connection


def test_settings_fail_closed():
    with pytest.raises(SystemExit):
        Settings.from_env({"CONFIG_SOURCE": "x"})
    with pytest.raises(SystemExit):
        Settings.from_env(
            {"CONFIG_SOURCE": "x", "STORE_MOUNT_PATH": "/m", "SDLC_ENV": "dev", "WORKSPACE_MODE": "local"}
        )
    with pytest.raises(SystemExit):
        Settings.from_env(
            {"CONFIG_SOURCE": "x", "STORE_MOUNT_PATH": "/m", "WORKSPACE_MODE": "job", "WORKSPACE_JOB": "j"}
        )
    s = Settings.from_env({"CONFIG_SOURCE": "x", "STORE_MOUNT_PATH": "/m", "SYSTEM_TOKEN_GITHUB": "ghp_xyz"})
    assert s.system_token("github") == "ghp_xyz" and s.system_token("bitbucket_cloud") is None
    assert "ghp_xyz" not in repr(s)


# The security and quality reviews (DEC-0018) ------------------------------------------------------------------------


def review_headers(subscription="ci_security_review", number=3, repo="org/payments", run_id="r-1"):
    return {
        **run_headers(subscription, run_id=run_id),
        "X-SDLC-Event-Type": "pull_request.opened",
        "X-SDLC-Event-Subject": f"{repo}#{number}",
    }


def implementation_pr(target, number=3, head=FEATURE):
    target.prs[number] = {
        "title": "[agentic-sdlc] Refunds",
        "head": head,
        "base": "main",
        "sha": "abc1234",
        "body": "Delivers PAY-7.",
    }
    target.files[number] = [{"filename": "refunds.py", "status": "added", "additions": 2, "patch": "+KEY = 'sk_live'"}]
    target.checks["abc1234"] = [{"name": "test", "status": "completed", "conclusion": "success", "output": {}}]


def test_a_review_reads_the_pull_request_and_comments_on_it_only(env):
    client, ctrl, target, *_ = env
    implementation_pr(target)
    headers = review_headers()
    assert listed(client, headers) >= {"pull_request_files", "pull_request_checks", "pull_request_review"}
    assert "workspace_run" not in listed(client, headers)
    files, error = call(client, "pull_request_files", headers, repo="org/payments", number=3)
    assert not error and files["files"][0]["path"] == "refunds.py"
    checks, _ = call(client, "pull_request_checks", headers, repo="org/payments", number=3)
    assert checks["head_sha"] == "abc1234" and checks["checks"][0]["conclusion"] == "success"
    assert checks["description"] == "Delivers PAY-7."
    approve, error = call(client, "pull_request_review", headers, body="LGTM", event="APPROVE")
    assert error and not target.reviews  # never an approval
    done, error = call(
        client,
        "pull_request_review",
        headers,
        body="One blocker.",
        comments=[{"path": "refunds.py", "line": 1, "body": "A live key in the code."}],
        findings=[{"severity": "blocker", "location": "refunds.py:1", "problem": "A live key.", "fix": "x" * 3_000}],
    )
    assert not error, done
    (posted,) = target.reviews[3]
    assert posted["event"] == "COMMENT" and posted["commit_id"] == "abc1234" and "security review" in posted["body"]
    links = yaml.safe_load(ctrl.file(FEATURE, f"features/{ID}/links.yaml"))
    assert links["writes"][-1]["action"] == "security_review"
    (kept,) = links["writes"][-1]["results"]["findings"]  # recorded for a revision (DEC-0021)
    assert kept["problem"] == "A live key." and len(kept["fix"]) == 1_000 and "evidence" not in kept
    assert links["writes"][-1]["results"]["commit"] == "abc1234"


def test_findings_at_the_teams_severity_become_one_jira_task_recorded_first(env):
    client, ctrl, target, *_ = env
    jira = SYSTEMS["jira"]
    implementation_pr(target)
    headers = review_headers()
    minor = [{"severity": "minor", "location": "refunds.py:1", "problem": "Naming."}]
    nothing, error = call(client, "finding_task", headers, findings=minor)
    assert not error and nothing["raised"] is False and len(jira.issues) == 1
    found = [
        {"severity": "blocker", "location": "refunds.py:1", "problem": "A live key.", "fix": "Use Secret Manager."},
        {"severity": "minor", "location": "refunds.py:2", "problem": "Naming."},
    ]
    task, error = call(client, "finding_task", headers, findings=found, review_url="https://gh/pr/3#review-1")
    assert not error, task
    assert task["raised"] and task["how"] == "created" and task["findings"] == 1
    issue = jira.issues[task["key"]]
    assert issue["type"] == "Task" and issue["summary"] == "[agentic-sdlc] Security findings: org/payments#3"
    assert (task["key"], "PAY-1") in jira.links and jira.web[0][1].endswith("/3")
    assert all(a.startswith("Basic ") for a in jira.auth)  # the system Jira account
    records = [p for p in ctrl.trees[FEATURE] if p.startswith("records/")]
    assert len(records) == 1 and "A live key." in ctrl.trees[FEATURE][records[0]]
    again, _ = call(client, "finding_task", review_headers(run_id="r-2"), findings=found)
    assert again["how"] == "updated" and again["key"] == task["key"] and jira.issues[task["key"]]["updated"]
    quality, _ = call(client, "finding_task", review_headers("ci_quality_review"), findings=found)
    assert quality["key"] != task["key"]  # one task per pull request and analysis


def test_a_pull_request_of_no_feature_raises_no_task(env):
    client, _, target, *_ = env
    implementation_pr(target, number=4, head="fix/typo")
    headers = review_headers(number=4)
    found = [{"severity": "blocker", "problem": "A live key."}]
    out, error = call(client, "finding_task", headers, findings=found)
    assert not error and out["raised"] is False and "not a feature's" in out["reason"]


def test_a_review_reads_only_the_teams_jira_and_needs_a_review_run(env):
    client, _, target, *_ = env
    implementation_pr(target)
    story, error = call(client, "jira_read_issue", review_headers(), key="PAY-2")
    assert not error and story["key"] == "PAY-2"
    other, error = call(client, "jira_read_issue", review_headers(), key="OPS-1")
    assert error and other["error"] == "constraint_denied"
    wrong, error = call(client, "pull_request_review", review_headers("ci_implement"), body="x")
    assert error and wrong["error"] == "not_allowed"  # not one of ci_implement's writes


# Operations (DEC-0030) -------------------------------------------------------------------------------------------


def ops_headers(subscription: str = "ops_alert_triage", run_id: str = "ops-1", subject: str = "") -> dict[str, str]:
    headers = run_headers(subscription, run_id=run_id)
    headers |= {
        "X-SDLC-Event-Source": "google_cloud",
        "X-SDLC-Event-Type": "alert.opened",
        "X-SDLC-Event-Subject": subject or "proj-dev/service/payments-api/incident/0.abc",
    }
    return headers


def test_logs_are_read_only_for_the_teams_declared_services_without_request_bodies(env):
    client, *_ = env
    cloud = SYSTEMS["cloud"]
    found, error = call(
        client, "ops_logs", ops_headers(), service="payments-api", minutes=30, revision="payments-api-00002-bad"
    )
    assert not error, found
    sent = json.loads(cloud.requests[-1].content)
    assert sent["resourceNames"] == ["projects/proj-dev"] and sent["pageSize"] == 100
    assert 'resource.labels.service_name="payments-api"' in sent["filter"]
    assert (
        'resource.labels.revision_name="payments-api-00002-bad"' in sent["filter"]
        and "severity>=WARNING" in sent["filter"]
    )
    first, second = found["entries"]
    assert first["message"] == "boom" and "card_number" not in json.dumps(first)
    assert first["request"] == {"method": "POST", "status": 500, "path": "/refunds", "latency": "0.4s"}
    assert len(second["message"]) == 2_000
    for bad, code in (
        ({"service": "billing-api"}, "constraint_denied"),
        ({"service": "payments-api", "project": "proj-prod"}, "constraint_denied"),
        ({"service": "payments-api", "job": "payments-settle"}, "invalid_argument"),
        ({"service": "payments-api", "minutes": 361}, "invalid_argument"),
        ({"service": "payments-api", "revision": 'x" OR severity>=DEBUG'}, "invalid_argument"),
        ({"job": "payments-settle", "end": "2020-01-01T00:00:00Z"}, "invalid_argument"),
    ):
        out, error = call(client, "ops_logs", ops_headers(), **bad)
        assert error and out["error"] == code, (bad, out)
    job, error = call(
        client, "ops_logs", ops_headers(), job="payments-settle", contains='say "hi"', execution="payments-settle-abc12"
    )
    assert not error
    sent = json.loads(cloud.requests[-1].content)["filter"]
    assert 'resource.type="cloud_run_job"' in sent and '"say \\"hi\\""' in sent and "payments-settle-abc12" in sent


def test_metrics_revisions_and_executions(env):
    client, *_ = env
    metrics, error = call(client, "ops_metrics", ops_headers(), service="payments-api", minutes=120)
    assert not error, metrics
    assert metrics["step_seconds"] == 120 and metrics["totals"] == {
        "requests": 190,
        "errors_5xx": 20,
        "error_ratio": 0.1053,
    }
    assert metrics["points"][1] == {
        "at": "2026-12-06T10:02:00Z",
        "requests": 100,
        "errors_5xx": 20,
        "error_ratio": 0.2,
        "p95_ms": 5300.0,
    }
    job, _ = call(client, "ops_metrics", ops_headers(), job="payments-settle")
    assert job["totals"] == {"failed": 1}
    revisions, error = call(client, "ops_revisions", ops_headers(), service="payments-api")
    assert not error, revisions
    newest, older = revisions["revisions"]
    assert newest["name"] == "payments-api-00002-bad" and newest["commit"] == DEPLOYED and newest["ready"] is False
    assert newest["ready_condition"]["reason"] == "HealthCheckContainerError" and older["traffic_percent"] == 100
    executions, _ = call(client, "ops_executions", ops_headers(), job="payments-settle")
    assert executions["executions"][0]["outcome"] == "failed"
    wrong, error = call(client, "ops_revisions", ops_headers(), job="payments-settle")
    assert error and wrong["error"] == "invalid_argument"


def test_traces_are_a_declared_services_own_requests_without_query_strings(env):
    client, *_ = env
    cloud = SYSTEMS["cloud"]
    found, error = call(
        client,
        "ops_traces",
        ops_headers(),
        service="payments-api",
        revision="payments-api-00002-bad",
        status="5xx",
        min_latency_ms=2000,
        minutes=30,
    )
    assert not error, found
    sent = cloud.requests[-1].url.params
    assert sent["filter"] == (
        "+faas.name:payments-api faas.version:payments-api-00002-bad- /http/status_code:5 latency:2000ms"
    )
    assert sent["orderBy"] == "duration desc" and sent["view"] == "COMPLETE" and sent["pageSize"] == "10"
    (request,) = found["requests"]  # the trace matched only through ledger-api is left out
    assert request == {
        "trace_id": "t-slow",
        "at": "2026-12-06T10:00:00.100Z",
        "revision": "payments-api-00002-bad",
        "method": "POST",
        "path": "/refunds",
        "status": 502,
        "latency_ms": 8800,
        "other_services": [
            {
                "service": "ledger-api",
                "revision": "ledger-api-00007-abc",
                "method": "POST",
                "path": "/ledger",
                "status": 504,
                "latency_ms": 8500,
            }
        ],
    }
    assert "secret" not in json.dumps(found) and found["truncated"] is True
    for bad, code in (
        ({"service": "billing-api"}, "constraint_denied"),
        ({"job": "payments-settle"}, "invalid_argument"),
        ({"service": "payments-api", "status": "2xx"}, "invalid_argument"),
        ({"service": "payments-api", "min_latency_ms": 0}, "invalid_argument"),
        ({"service": "payments-api", "revision": "x faas.name:billing"}, "invalid_argument"),
        ({"service": "payments-api", "limit": 21}, "invalid_argument"),
    ):
        out, error = call(client, "ops_traces", ops_headers(), **bad)
        assert error and out["error"] == code, (bad, out)


def record_of(tmp_store: Path, fp: str) -> dict:
    from sdlc_artifacts import TeamArtifacts
    from sdlc_control import front_matter

    found = TeamArtifacts(tmp_store).read("payments", fp)
    return found | {"meta": front_matter(found["content"])}


def test_a_record_is_one_team_artifact_per_fingerprint_with_its_occurrences(env, tmp_path):
    client, *_ = env
    args = {"service": "payments-api", "source": "alert", "policy": "payments-api 5xx ratio"}
    first, error = call(
        client,
        "incident_record",
        ops_headers(),
        **args,
        title="Refunds fail with 5xx",
        summary="A bad deploy.",
        evidence=["20% 5xx at 10:02"],
    )
    assert not error, first
    assert (
        first["created"]
        and first["kind"] == "incident"
        and first["state"] == "open"
        and first["fingerprint"].startswith("alert-payments-api-")
    )
    again, _ = call(client, "incident_record", ops_headers(run_id="ops-2"), **args, impact="Refunds fail.")
    assert not again["created"] and again["new_occurrence"] is False and again["occurrences"] == 1  # the same incident
    later, _ = call(
        client,
        "incident_record",
        ops_headers(run_id="ops-3", subject="proj-dev/service/payments-api/incident/0.def"),
        **args,
    )
    assert later["fingerprint"] == first["fingerprint"] and later["occurrences"] == 2 and later["version"] == 3
    record = record_of(tmp_path / "store", first["fingerprint"])
    assert record["kind"] == "incident" and record["state"] == "open" and record["team"] == "payments"
    assert record["meta"]["sections"] == {
        "summary": "A bad deploy.",
        "evidence": ["20% 5xx at 10:02"],
        "impact": "Refunds fail.",
    }
    assert "## Timeline" in record["content"] and "# Incident: Refunds fail with 5xx" in record["content"]
    other, _ = call(
        client,
        "incident_record",
        ops_headers(),
        service="payments-api",
        source="alert",
        policy="p95 latency",
        title="Slow",
    )
    assert other["fingerprint"] != first["fingerprint"]
    for bad, code in (
        ({"service": "payments-api", "source": "alert", "title": "x"}, "invalid_argument"),  # an alert needs its policy
        ({"service": "payments-api", "source": "rollout"}, "invalid_argument"),  # a new record needs a title
        ({"service": "billing-api", "source": "rollout", "title": "x"}, "constraint_denied"),
        (
            {"job": "payments-settle", "source": "job", "title": "x", "links": ["javascript:alert(1)"]},
            "invalid_argument",
        ),
    ):
        out, error = call(client, "incident_record", ops_headers(), **bad)
        assert error and out["error"] == code, (bad, out)


def confirm_record(ctrl: FakeGitHub, kind: str, fp: str, by: str = "grace", number: int = 40) -> None:
    """A team member's record pull request on the control repository, merged by `by`."""
    branch = f"agentic-sdlc/{kind}/{fp}"
    meta = {"fingerprint": fp, "kind": kind, "title": "Refunds fail with 5xx", "confirmed_by": "ada@example.test"}
    ctrl.trees[branch] = {}
    ctrl.push(branch, f"{kind}s/{fp}.md", with_front_matter("# Incident: Refunds fail with 5xx\n\nA bad deploy.", meta))
    ctrl.prs[number] = {"title": "[agentic-sdlc] Incident: x", "head": branch, "base": "main", "body": ""}
    ctrl.merge(number, by=by)


def test_a_jira_issue_only_for_a_record_a_person_merged_and_only_once(env, tmp_path):
    client, ctrl, *_ = env
    jira = SYSTEMS["jira"]
    record, _ = call(
        client,
        "incident_record",
        ops_headers(),
        service="payments-api",
        source="alert",
        policy="5xx",
        title="Refunds fail with 5xx",
    )
    fp = record["fingerprint"]
    refused, error = call(client, "incident_jira", ops_headers("ops_confirm"), fingerprint=fp)
    assert error and refused["error"] == "not_approved" and len(jira.issues) == 1
    nothing, error = call(client, "incident_jira", ops_headers(), fingerprint=fp, comment="Seen again.")
    assert error and nothing["error"] == "not_approved"
    confirm_record(ctrl, "incident", fp, by="sdlc-bot")  # a machine user's merge approves nothing
    refused, error = call(client, "incident_jira", ops_headers("ops_confirm"), fingerprint=fp)
    assert error and refused["error"] == "not_approved" and "system account" in refused["message"]
    confirm_record(ctrl, "bug", fp, number=41)  # the member changed the kind to bug; a person merged it
    issue, error = call(client, "incident_jira", ops_headers("ops_confirm"), fingerprint=fp)
    assert not error, issue
    assert issue["how"] == "created" and issue["kind"] == "bug" and issue["pull_request"] == 41
    created = jira.issues[issue["key"]]
    assert created["type"] == "Bug" and created["summary"] == "[agentic-sdlc] Bug: Refunds fail with 5xx"
    assert created["fields"]["labels"] == ["sdlc-bug", f"sdlc-fp-{fp}"]
    assert "A bad deploy." in json.dumps(created["fields"]["description"]) and "confirmed_by" not in json.dumps(
        created["fields"]
    )
    assert issue["key"] in ctrl.comments[41][0]
    kept = record_of(tmp_path / "store", fp)
    assert kept["state"] == "confirmed" and kept["jira"] == issue["key"] and kept["kind"] == "bug"
    again, _ = call(client, "incident_jira", ops_headers("ops_confirm", run_id="ops-9"), fingerprint=fp)
    assert again["how"] == "existing" and again["key"] == issue["key"] and len(jira.issues) == 2
    later, _ = call(
        client,
        "incident_record",
        ops_headers(run_id="ops-4", subject="x/incident/2"),
        service="payments-api",
        source="alert",
        policy="5xx",
    )
    assert later["jira"] == issue["key"] and later["state"] == "confirmed" and later["kind"] == "bug"
    noted, error = call(client, "incident_jira", ops_headers(), fingerprint=fp, comment="Seen again at 11:00.")
    assert not error and noted["how"] == "commented" and "Seen again" in json.dumps(jira.comments[issue["key"]])


def test_a_deployments_outcome_goes_on_its_commit_and_pull_request(env):
    client, _, target, *_ = env
    target.commit_pulls[DEPLOYED_FULL] = [7]
    headers = ops_headers(
        "ops_deployment_check", subject="proj-dev/service/payments-api/revision/payments-api-00002-bad"
    )
    done, error = call(
        client,
        "commit_comment",
        headers,
        service="payments-api",
        revision="payments-api-00002-bad",
        body="Rollout failed: health check.",
    )
    assert not error, done
    assert done["commit"] == DEPLOYED_FULL and done["pull_request"]["number"] == 7
    assert (
        "Rollout failed" in target.commit_comments[DEPLOYED_FULL][0]
        and "payments-api-00002-bad" in target.comments[7][0]
    )
    unknown, error = call(
        client, "commit_comment", headers, service="payments-api", revision="payments-api-00009-zzz", body="x"
    )
    assert error and unknown["error"] == "not_found"
    not_declared, error = call(
        client,
        "commit_comment",
        ops_headers("ops_alert_triage"),
        service="payments-api",
        revision="payments-api-00002-bad",
        body="x",
    )
    assert error and not_declared["error"] == "not_allowed"  # not one of ops_alert_triage's writes
