"""Operations reads for operations_agent (DEC-0030, FR-SDLC-008, FR-SDLC-009): `ops_read`.

Logs, metrics, traces, revisions and job executions of the Cloud Run services and jobs the run's team declares in
`systems.google_cloud`, and nothing else: each tool names one declared service or job, and every query is built here
from the declaration, never from text the agent passes. The service account reads with roles/logging.viewer,
roles/monitoring.viewer, roles/cloudtrace.user, roles/run.viewer and roles/artifactregistry.reader (the commit of a
revision's image); nothing here changes a service, a revision or traffic.

Bounds: a window of at most 6 hours ending at most 30 days ago, at most 200 log entries of at most 2,000 characters
each, at most 20 revisions, executions or traces. Log entries keep their message and the request's method, status, path
and latency; request bodies, query strings and other payload fields are left out. Traces keep only Cloud Run's request
spans: service, revision, method, path, status and latency.
"""

import asyncio
import math
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx

from event_agent_mcp.errors import ToolError

if TYPE_CHECKING:
    from event_agent_mcp.platform import Platform, Run

LOGGING = "https://logging.googleapis.com/v2"
MONITORING = "https://monitoring.googleapis.com/v3"
RUN = "https://run.googleapis.com/v2"
TRACE = "https://cloudtrace.googleapis.com/v1"
REGISTRY = "https://artifactregistry.googleapis.com/v1"
SCOPE = "https://www.googleapis.com/auth/cloud-platform"

MAX_MINUTES, MAX_ENTRIES, MAX_MESSAGE, MAX_ITEMS, MAX_POINTS = 360, 200, 2_000, 20, 60
OLDEST_DAYS = 30
SEVERITIES = ("DEFAULT", "DEBUG", "INFO", "NOTICE", "WARNING", "ERROR", "CRITICAL", "ALERT", "EMERGENCY")
NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
INSTANCE = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")  # a revision or an execution
COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
INDEX_TYPES = "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json"
RECENT_VERSIONS = 20  # the package's newest versions searched for an index holding a revision's image
# An Artifact Registry image by digest, as Cloud Run reports a revision's image: <location>-docker.pkg.dev/<project>/
# <repository>/<package>@sha256:<hex>.
DIGEST = re.compile(
    r"^(?P<location>[a-z0-9-]+)-docker\.pkg\.dev/(?P<project>[a-z0-9-]+)/(?P<repository>[a-z0-9-]+)/"
    r"(?P<package>[a-z0-9._/-]+)@(?P<digest>sha256:[0-9a-f]{64})$"
)
MESSAGE_KEYS = ("message", "msg", "error", "event")
STATUS_CLASSES = ("5xx", "4xx")
MAX_LATENCY_MS = 600_000
MAX_CALLS = 10  # other services' spans kept per trace


class GoogleCloud:
    """The Google Cloud REST APIs, with this service's credentials (Application Default Credentials locally, the
    service account on Cloud Run). Tests give a token function and a transport."""

    def __init__(self, token: Callable[[], str] | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self._token = token
        self._transport = transport
        self._credentials = None

    async def _bearer(self) -> str:
        if self._token is not None:
            return self._token()
        import google.auth
        from google.auth.transport.requests import Request

        def refresh() -> str:
            if self._credentials is None:
                self._credentials, _ = google.auth.default(scopes=[SCOPE])
            if not self._credentials.valid:
                self._credentials.refresh(Request())
            return self._credentials.token

        return await asyncio.to_thread(refresh)

    async def request(
        self, method: str, url: str, *, params: Any = None, json: Any = None, accept: str = "application/json"
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {await self._bearer()}", "Accept": accept}
        try:
            async with httpx.AsyncClient(timeout=30, transport=self._transport) as client:
                response = await client.request(method, url, params=params, json=json, headers=headers)
        except httpx.HTTPError as exc:
            raise ToolError("downstream_unavailable", "Google Cloud did not answer") from exc
        if response.status_code >= 400:
            code = {403: "forbidden", 404: "not_found", 400: "invalid"}.get(response.status_code, "unavailable")
            raise ToolError(f"downstream_{code}", f"Google Cloud answered {response.status_code}")
        return response.json() if response.content else {}


# What the run's team declares --------------------------------------------------------------------------------


def declared(run: "Run", args: dict[str, Any], kinds: tuple[str, ...] = ("service", "job")) -> dict[str, str]:
    """The one service or job the call names, found in the run's team's `systems.google_cloud`:
    {kind, name, project, region, source_repo}."""
    given = [k for k in kinds if args.get(k)]
    if len(given) != 1:
        raise ToolError("invalid_argument", f"name exactly one {' or '.join(kinds)}")
    kind = given[0]
    name, project = args[kind], args.get("project")
    if not isinstance(name, str) or not NAME.match(name):
        raise ToolError("invalid_argument", f"{kind} is a Cloud Run {kind} name")
    systems = (run.bundle.config.get("team_systems") or {}).get(run.team) or {}
    for entry in systems.get("google_cloud") or ():
        if name in (entry.get(f"{kind}s") or ()) and project in (None, "", entry["project"]):
            return {
                "kind": kind,
                "name": name,
                "project": entry["project"],
                "region": entry["region"],
                "source_repo": entry.get("source_repo") or "",
            }
    raise ToolError("constraint_denied", f"{kind} {name} is not one of team {run.team}'s declared {kind}s")


def _cloud(platform: "Platform") -> GoogleCloud:
    if platform.cloud is None:
        raise ToolError("unavailable", "Google Cloud reads are not set up in this environment")
    return platform.cloud


def window(args: dict[str, Any], default: int = 60) -> tuple[datetime, datetime]:
    """(start, end) of the call's window: `minutes` (at most 6 hours) ending at `end` (default now)."""
    minutes = args.get("minutes", default)
    if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= MAX_MINUTES:
        raise ToolError("invalid_argument", f"minutes is 1 to {MAX_MINUTES}")
    now = datetime.now(UTC)
    end = now
    if args.get("end"):
        try:
            end = datetime.fromisoformat(str(args["end"]).replace("Z", "+00:00"))
        except ValueError:
            raise ToolError("invalid_argument", "end is an RFC 3339 time, such as 2026-12-06T10:00:00Z") from None
        if end.tzinfo is None:
            end = end.replace(tzinfo=UTC)
        if end > now + timedelta(minutes=5) or end < now - timedelta(days=OLDEST_DAYS):
            raise ToolError("invalid_argument", f"end is within the last {OLDEST_DAYS} days")
        end = min(end, now)
    return end - timedelta(minutes=minutes), end


def _time(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instance(args: dict[str, Any], key: str) -> str | None:
    value = args.get(key)
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not INSTANCE.match(value):
        raise ToolError("invalid_argument", f"{key} is a Cloud Run {key} name")
    return value


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ops_logs ---------------------------------------------------------------------------------------------------------


def _message(entry: dict[str, Any]) -> str:
    if isinstance(entry.get("textPayload"), str):
        return entry["textPayload"]
    payload = entry.get("jsonPayload")
    if isinstance(payload, dict):
        for key in MESSAGE_KEYS:
            if isinstance(payload.get(key), str):
                return payload[key]
        return ""
    proto = entry.get("protoPayload")
    if isinstance(proto, dict):
        status = proto.get("status") or {}
        return str(status.get("message") or proto.get("methodName") or "")
    return ""


def _request(entry: dict[str, Any]) -> dict[str, Any] | None:
    http = entry.get("httpRequest")
    if not isinstance(http, dict):
        return None
    url = str(http.get("requestUrl") or "")
    path = re.sub(r"^[a-z]+://[^/]+", "", url).split("?", 1)[0][:300]
    return {
        "method": http.get("requestMethod"),
        "status": http.get("status"),
        "path": path,
        "latency": http.get("latency"),
    }


async def ops_logs(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    target = declared(run, args)
    start, end = window(args)
    severity = str(args.get("severity") or "WARNING").upper()
    if severity not in SEVERITIES:
        raise ToolError("invalid_argument", f"severity is one of {', '.join(SEVERITIES)}")
    limit = args.get("limit", 100)
    if not isinstance(limit, int) or not 1 <= limit <= MAX_ENTRIES:
        raise ToolError("invalid_argument", f"limit is 1 to {MAX_ENTRIES}")
    parts = [f'resource.labels.location="{target["region"]}"']
    if target["kind"] == "service":
        parts += ['resource.type="cloud_run_revision"', f'resource.labels.service_name="{target["name"]}"']
        if revision := _instance(args, "revision"):
            parts.append(f'resource.labels.revision_name="{revision}"')
    else:
        parts += ['resource.type="cloud_run_job"', f'resource.labels.job_name="{target["name"]}"']
        if execution := _instance(args, "execution"):
            parts.append(f'labels."run.googleapis.com/execution_name"="{execution}"')
    parts += [f"severity>={severity}", f'timestamp>="{_time(start)}"', f'timestamp<="{_time(end)}"']
    contains = args.get("contains")
    if contains:
        if not isinstance(contains, str) or len(contains) > 100:
            raise ToolError("invalid_argument", "contains is a text of at most 100 characters")
        parts.append(_quoted(contains))
    body = {
        "resourceNames": [f"projects/{target['project']}"],
        "filter": " AND ".join(parts),
        "orderBy": "timestamp desc",
        "pageSize": limit,
    }
    found = await _cloud(platform).request("POST", f"{LOGGING}/entries:list", json=body)
    entries = []
    for entry in (found.get("entries") or [])[:limit]:
        labels = (entry.get("resource") or {}).get("labels") or {}
        item = {
            "at": entry.get("timestamp"),
            "severity": entry.get("severity", "DEFAULT"),
            "message": _message(entry)[:MAX_MESSAGE],
            "revision": labels.get("revision_name"),
            "execution": (entry.get("labels") or {}).get("run.googleapis.com/execution_name"),
            "log": str(entry.get("logName") or "").rsplit("/", 1)[-1],
        }
        if request := _request(entry):
            item["request"] = request
        entries.append({k: v for k, v in item.items() if v not in (None, "")})
    return {
        **{k: target[k] for k in ("kind", "name", "project", "region")},
        "from": _time(start),
        "to": _time(end),
        "severity": severity,
        "entries": entries,
        "truncated": bool(found.get("nextPageToken")),
    }


# ops_metrics ------------------------------------------------------------------------------------------------------


async def _series(
    platform: "Platform", project: str, filter_: str, start: datetime, end: datetime, step: int, **aggregation: Any
) -> list[dict[str, Any]]:
    params = {
        "filter": filter_,
        "interval.startTime": _time(start),
        "interval.endTime": _time(end),
        "aggregation.alignmentPeriod": f"{step}s",
        **{f"aggregation.{k}": v for k, v in aggregation.items()},
    }
    found = await _cloud(platform).request("GET", f"{MONITORING}/projects/{project}/timeSeries", params=params)
    return found.get("timeSeries") or []


def _value(point: dict[str, Any]) -> float:
    value = point.get("value") or {}
    for key in ("int64Value", "doubleValue"):
        if key in value:
            return float(value[key])
    return 0.0


def _points(series: dict[str, Any]) -> dict[str, float]:
    return {str((p.get("interval") or {}).get("endTime")): _value(p) for p in series.get("points") or ()}


async def ops_metrics(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    """Per step: a service's requests, 5xx responses, 5xx ratio and p95 latency; or a job's executions by outcome."""
    target = declared(run, args)
    start, end = window(args)
    minutes = max(1, round((end - start).total_seconds() / 60))
    step = 60 * max(1, math.ceil(minutes / MAX_POINTS))
    where = f'resource.labels.location="{target["region"]}"'
    rows: dict[str, dict[str, float]] = {}
    if target["kind"] == "service":
        service = f'resource.type="cloud_run_revision" AND resource.labels.service_name="{target["name"]}" AND {where}'
        counts = await _series(
            platform,
            target["project"],
            f'metric.type="run.googleapis.com/request_count" AND {service}',
            start,
            end,
            step,
            perSeriesAligner="ALIGN_DELTA",
            crossSeriesReducer="REDUCE_SUM",
            groupByFields="metric.labels.response_code_class",
        )
        for series in counts:
            klass = ((series.get("metric") or {}).get("labels") or {}).get("response_code_class", "")
            for at, value in _points(series).items():
                row = rows.setdefault(at, {"requests": 0.0, "errors_5xx": 0.0})
                row["requests"] += value
                if klass == "5xx":
                    row["errors_5xx"] += value
        latency = await _series(
            platform,
            target["project"],
            f'metric.type="run.googleapis.com/request_latencies" AND {service}',
            start,
            end,
            step,
            perSeriesAligner="ALIGN_DELTA",
            crossSeriesReducer="REDUCE_PERCENTILE_95",
        )
        for series in latency:
            for at, value in _points(series).items():
                rows.setdefault(at, {"requests": 0.0, "errors_5xx": 0.0})["p95_ms"] = round(value, 1)
        points = []
        for at in sorted(rows):
            row = rows[at]
            ratio = row["errors_5xx"] / row["requests"] if row["requests"] else 0.0
            points.append(
                {"at": at, **{k: int(v) for k, v in row.items() if k != "p95_ms"}, "error_ratio": round(ratio, 4)}
            )
            if "p95_ms" in row:
                points[-1]["p95_ms"] = row["p95_ms"]
        requests = sum(p["requests"] for p in points)
        errors = sum(p["errors_5xx"] for p in points)
        totals = {
            "requests": requests,
            "errors_5xx": errors,
            "error_ratio": round(errors / requests, 4) if requests else 0.0,
        }
    else:
        job = f'resource.type="cloud_run_job" AND resource.labels.job_name="{target["name"]}" AND {where}'
        found = await _series(
            platform,
            target["project"],
            f'metric.type="run.googleapis.com/job/completed_execution_count" AND {job}',
            start,
            end,
            step,
            perSeriesAligner="ALIGN_DELTA",
            crossSeriesReducer="REDUCE_SUM",
            groupByFields="metric.labels.result",
        )
        for series in found:
            result = ((series.get("metric") or {}).get("labels") or {}).get("result", "unknown")
            for at, value in _points(series).items():
                rows.setdefault(at, {})[result] = rows.get(at, {}).get(result, 0.0) + value
        points = [{"at": at, **{k: int(v) for k, v in rows[at].items()}} for at in sorted(rows)]
        totals: dict[str, Any] = {}
        for point in points:
            for key, value in point.items():
                if key != "at":
                    totals[key] = totals.get(key, 0) + value
    return {
        **{k: target[k] for k in ("kind", "name", "project", "region")},
        "from": _time(start),
        "to": _time(end),
        "step_seconds": step,
        "points": points,
        "totals": totals,
    }


# ops_revisions and ops_executions ---------------------------------------------------------------------------------


def _limit(args: dict[str, Any], default: int = 10) -> int:
    limit = args.get("limit", default)
    if not isinstance(limit, int) or not 1 <= limit <= MAX_ITEMS:
        raise ToolError("invalid_argument", f"limit is 1 to {MAX_ITEMS}")
    return limit


def _condition(item: dict[str, Any], kind: str) -> dict[str, str]:
    for c in item.get("conditions") or ():
        if c.get("type") == kind:
            return {
                "state": str(c.get("state") or ""),
                "reason": str(c.get("reason") or ""),
                "message": str(c.get("message") or "")[:500],
            }
    return {}


def commit_of(image: str) -> str | None:
    """The commit an image is tagged with (the platform tags images with the 12-character commit), or None."""
    tail = image.rsplit("/", 1)[-1]
    if "@" in tail or ":" not in tail:
        return None
    tag = tail.rsplit(":", 1)[-1]
    return tag if COMMIT.match(tag) else None


def _base(target: dict[str, str]) -> str:
    return f"{RUN}/projects/{target['project']}/locations/{target['region']}/{target['kind']}s/{target['name']}"


async def commit_of_digest(cloud: GoogleCloud, image: str) -> str | None:
    """The commit an Artifact Registry image given by digest is tagged with, or None (roles/artifactregistry.reader).
    Cloud Run reports every revision's image by digest. A plain image's tag points at that digest; a multi-platform
    build (Docker's default, with its provenance attestation) tags the image index, and Cloud Run runs one image in
    it, so the package's newest commit-tagged indexes are searched for it. A registry that cannot be read leaves the
    commit unknown."""
    match = DIGEST.match(image)
    if not match:
        return None
    digest = match["digest"]
    package = (
        f"projects/{match['project']}/locations/{match['location']}/repositories/{match['repository']}/packages/"
        + match["package"].replace("/", "%2F")
    )
    try:
        found = await cloud.request(
            "GET", f"{REGISTRY}/{package}/tags", params={"filter": f'version="{package}/versions/{digest}"'}
        )
        tags = [str(t.get("name") or "").rsplit("/", 1)[-1] for t in found.get("tags") or ()]
        if commit := next((t for t in tags if COMMIT.match(t)), None):
            return commit
        params = {"orderBy": "update_time desc", "pageSize": RECENT_VERSIONS, "view": "FULL"}
        versions = (await cloud.request("GET", f"{REGISTRY}/{package}/versions", params=params)).get("versions") or ()
    except ToolError:
        return None
    manifests = f"https://{match['location']}-docker.pkg.dev/v2/{match['project']}/{match['repository']}/{match['package']}/manifests"
    for version in versions:
        tagged = [str(t.get("name") or "").rsplit("/", 1)[-1] for t in version.get("relatedTags") or ()]
        commit = next((t for t in tagged if COMMIT.match(t)), None)
        index = str(version.get("name") or "").rsplit("/", 1)[-1]
        if not commit or not index.startswith("sha256:"):
            continue
        try:
            found = await cloud.request("GET", f"{manifests}/{index}", accept=INDEX_TYPES)
        except ToolError:
            continue
        if any(isinstance(m, dict) and m.get("digest") == digest for m in found.get("manifests") or ()):
            return commit
    return None


async def revisions(platform: "Platform", target: dict[str, str], limit: int = 10) -> list[dict[str, Any]]:
    cloud = _cloud(platform)
    base = _base(target)
    service = await cloud.request("GET", base)
    traffic = {
        str(t.get("revision") or ""): int(t.get("percent") or 0)
        for t in service.get("trafficStatuses") or ()
        if t.get("revision")
    }
    found = await cloud.request("GET", f"{base}/revisions", params={"pageSize": MAX_ITEMS})
    items = sorted(found.get("revisions") or [], key=lambda r: str(r.get("createTime") or ""), reverse=True)
    out = []
    commits: dict[str, str | None] = {}
    for item in items[:limit]:
        name = str(item.get("name") or "").rsplit("/", 1)[-1]
        image = str(((item.get("containers") or [{}])[0]).get("image") or "")
        if image not in commits:
            commits[image] = commit_of(image) or await commit_of_digest(cloud, image)
        ready = _condition(item, "Ready")
        out.append(
            {
                "name": name,
                "created": item.get("createTime"),
                "image": image,
                "commit": commits[image],
                "ready": ready.get("state") == "CONDITION_SUCCEEDED",
                "ready_condition": ready,
                "traffic_percent": traffic.get(name, 0),
            }
        )
    return out


async def ops_revisions(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    target = declared(run, args, ("service",))
    found = await revisions(platform, target, _limit(args))
    return {**{k: target[k] for k in ("name", "project", "region", "source_repo")}, "revisions": found}


async def ops_executions(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    target = declared(run, args, ("job",))
    limit = _limit(args)
    found = await _cloud(platform).request("GET", f"{_base(target)}/executions", params={"pageSize": limit})
    out = []
    for item in (found.get("executions") or [])[:limit]:
        completed = _condition(item, "Completed")
        outcome = {"CONDITION_SUCCEEDED": "succeeded", "CONDITION_FAILED": "failed"}.get(completed.get("state", ""))
        if item.get("cancelledCount"):
            outcome = "cancelled"
        out.append(
            {
                "name": str(item.get("name") or "").rsplit("/", 1)[-1],
                "created": item.get("createTime"),
                "started": item.get("startTime"),
                "completed": item.get("completionTime"),
                "tasks": item.get("taskCount"),
                "succeeded": item.get("succeededCount", 0),
                "failed": item.get("failedCount", 0),
                "outcome": outcome or "running",
                "condition": completed,
                "image": str(((((item.get("template") or {}).get("containers")) or [{}])[0]).get("image") or ""),
            }
        )
    return {**{k: target[k] for k in ("name", "project", "region")}, "executions": out}


# ops_traces -------------------------------------------------------------------------------------------------------


def _span_ms(span: dict[str, Any]) -> int | None:
    try:
        start = datetime.fromisoformat(str(span["startTime"]).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(span["endTime"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return None
    return round((end - start).total_seconds() * 1000)


def _span(span: dict[str, Any]) -> dict[str, Any]:
    """A Cloud Run request span: Cloud Run labels it with its service (faas.name) and its revision and instance
    (faas.version, <revision>-<instance>). Its name is the request's path; the URL label (with its query) is left
    out."""
    labels = span.get("labels") or {}
    version = str(labels.get("faas.version") or "")
    status = labels.get("/http/status_code")
    item = {
        "service": labels.get("faas.name"),
        "revision": version.rsplit("-", 1)[0] if version.count("-") >= 3 else version or None,
        "method": labels.get("/http/method"),
        "path": str(span.get("name") or "").split("?", 1)[0][:300],
        "status": int(status) if str(status or "").isdigit() else None,
        "latency_ms": _span_ms(span),
    }
    return {k: v for k, v in item.items() if v not in (None, "")}


async def ops_traces(platform: "Platform", run: "Run", args: dict[str, Any]) -> dict[str, Any]:
    """A declared service's requests in a window from Cloud Trace, slowest first: Cloud Run traces every request, and a
    trace holds one span per Cloud Run service it passed through. The filter matches a trace with any span of the
    service; only traces in which the service's own span matches are returned."""
    target = declared(run, args, ("service",))
    start, end = window(args)
    limit = _limit(args)
    parts = [f"+faas.name:{target['name']}"]
    if revision := _instance(args, "revision"):
        parts.append(f"faas.version:{revision}-")
    status = args.get("status")
    if status not in (None, ""):
        if status not in STATUS_CLASSES:
            raise ToolError("invalid_argument", f"status is one of {', '.join(STATUS_CLASSES)}")
        parts.append(f"/http/status_code:{status[0]}")
    least = args.get("min_latency_ms")
    if least not in (None, ""):
        if not isinstance(least, int) or isinstance(least, bool) or not 1 <= least <= MAX_LATENCY_MS:
            raise ToolError("invalid_argument", f"min_latency_ms is 1 to {MAX_LATENCY_MS}")
        parts.append(f"latency:{least}ms")
    params = {
        "view": "COMPLETE",
        "startTime": _time(start),
        "endTime": _time(end),
        "filter": " ".join(parts),
        "orderBy": "duration desc",
        "pageSize": limit,
    }
    found = await _cloud(platform).request("GET", f"{TRACE}/projects/{target['project']}/traces", params=params)
    requests = []
    for trace in found.get("traces") or ():
        spans = [s for s in trace.get("spans") or () if (s.get("labels") or {}).get("faas.name")]
        own = [s for s in spans if s["labels"]["faas.name"] == target["name"]]
        if not own:
            continue
        span = max(own, key=lambda s: _span_ms(s) or 0)
        item = _span(span)
        if revision and not str(item.get("revision") or "").startswith(revision):
            continue
        if status and not str(item.get("status") or "").startswith(status[0]):
            continue
        others = sorted(
            (_span(s) for s in spans if s["labels"]["faas.name"] != target["name"]),
            key=lambda s: s.get("latency_ms") or 0,
            reverse=True,
        )
        item.pop("service", None)
        requests.append(
            {
                "trace_id": trace.get("traceId"),
                "at": span.get("startTime"),
                **item,
                "other_services": others[:MAX_CALLS],
            }
        )
    return {
        **{k: target[k] for k in ("name", "project", "region")},
        "from": _time(start),
        "to": _time(end),
        "requests": requests[:limit],
        "truncated": bool(found.get("nextPageToken")),
    }
