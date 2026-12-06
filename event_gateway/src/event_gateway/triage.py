"""Verifying a delivery and matching it to the subscriptions declared in configuration (FR-TRIG-001, DEC-0015).

Only metadata is read: the provider and event type, the repository and which team it belongs to (only the teams the
system identity acts for), whether a pull request was merged, and its base and head branches. The branch filters'
named groups become the run's inputs.

A run is named by the event's facts, not its delivery (DEC-0018): a pull request's repository, number and commit (the
merge commit once merged, else the head commit), the subscription, and what a request added (the target repository,
a hash of the feedback, a revision's token). A webhook, a simulation and a request for the same facts therefore
name the same run, and it runs once.

Google Cloud events (DEC-0030) are Cloud Monitoring incidents, delivered by a webhook notification channel with basic
authentication. The policy's user label `sdlc_event` says what it stands for (`alert`, `deployment`,
`job_execution`) and `sdlc_action` the action of an opened incident (`ready`, `failed`; an alert is `opened`); a closed
incident is `closed`. The team is the one whose `systems.google_cloud` declares the service or job in that project,
and the run is named by the incident's facts: the incident and its state for an alert, the revision or the execution
otherwise.
"""

import base64
import hashlib
import hmac
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

GITHUB = "github"
GOOGLE_CLOUD = "google_cloud"
CLOUD_TYPES = ("alert", "deployment", "job_execution")
CLOUD_ACTIONS = ("ready", "failed")
LABEL = re.compile(r"^[A-Za-z0-9._:/@-]{1,200}$")


def verify_github(secret: bytes | None, body: bytes, signature: str | None) -> bool:
    """`X-Hub-Signature-256`: sha256=<hex HMAC of the raw body with the webhook's secret>, compared in constant time."""
    if not secret or not signature or not signature.startswith("sha256="):
        return False
    expected = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.removeprefix("sha256="))


def verify_basic(secret: bytes | None, authorization: str | None) -> bool:
    """`Authorization: Basic <base64 user:password>`: the password is the provider's webhook secret, compared in
    constant time; the user name is not checked."""
    if not secret or not authorization or not authorization.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(authorization.removeprefix("Basic ").strip(), validate=True)
    except ValueError:
        return False
    _, sep, password = decoded.partition(b":")
    return bool(sep) and hmac.compare_digest(password, secret)


@dataclass(frozen=True)
class Event:
    """What the gateway knows about one verified delivery, all metadata."""

    provider: str
    type: str
    delivery_id: str
    action: str = ""
    repository: str = ""
    merged: bool | None = None
    base_branch: str = ""
    head_branch: str = ""
    subject: str = ""
    actor: str = ""  # attribution only; never grants anything (FR-IDN-004)
    number: int = 0
    head_sha: str = ""
    merge_commit: str = ""
    # A Google Cloud event (DEC-0030): the project, the service or job, and what the run is told.
    project: str = ""
    service: str = ""
    job: str = ""
    cloud: tuple[tuple[str, str], ...] = ()

    def facts(self) -> str:
        """What names this event's runs: for a pull request its repository, number and commit; for a Google Cloud
        event its subject (the incident and its state, the revision or the execution); else the delivery."""
        commit = self.merge_commit if self.merged else self.head_sha
        if self.type == "pull_request" and self.number and commit:
            return f"{self.provider}|{self.repository.lower()}#{self.number}@{commit}"
        if self.provider == GOOGLE_CLOUD and self.subject:
            return f"{self.provider}|{self.type}.{self.action}|{self.subject}"
        return f"delivery|{self.delivery_id}"

    def metadata(self) -> dict[str, str]:
        return {
            "event_source": self.provider,
            "event_type": f"{self.type}.{self.action}" if self.action else self.type,
            "delivery_id": self.delivery_id,
            "subject": self.subject,
        }


def github_event(event_type: str, delivery_id: str, payload: Mapping[str, Any]) -> Event:
    repo = str((payload.get("repository") or {}).get("full_name") or "")
    pr = payload.get("pull_request") or {}
    number = pr.get("number")
    return Event(
        provider=GITHUB,
        type=event_type,
        delivery_id=delivery_id,
        action=str(payload.get("action") or ""),
        repository=repo,
        merged=bool(pr.get("merged")) if pr else None,
        base_branch=str((pr.get("base") or {}).get("ref") or ""),
        head_branch=str((pr.get("head") or {}).get("ref") or ""),
        subject=f"{repo}#{number}" if number else repo,
        actor=str((payload.get("sender") or {}).get("login") or ""),
        number=int(number or 0),
        head_sha=str((pr.get("head") or {}).get("sha") or ""),
        merge_commit=str(pr.get("merge_commit_sha") or "") if pr.get("merged") else "",
    )


def _labels(*maps: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for found in maps:
        if isinstance(found, Mapping):
            for key, value in found.items():
                if isinstance(key, str) and isinstance(value, str | int) and LABEL.match(str(value)):
                    out.setdefault(key, str(value))
    return out


def cloud_event(payload: Mapping[str, Any]) -> Event | None:
    """The event a Cloud Monitoring notification (schema 1.2) stands for, or None when it is not one the platform
    declares: the policy names no `sdlc_event`, or the incident names no service or job. Only metadata is kept."""
    incident = payload.get("incident")
    if not isinstance(incident, Mapping):
        return None
    policy_labels = _labels(incident.get("policy_user_labels"))
    kind = policy_labels.get("sdlc_event", "")
    if kind not in CLOUD_TYPES:
        return None
    resource = incident.get("resource") or {}
    metadata = incident.get("metadata") or {}
    labels = _labels(
        resource.get("labels") if isinstance(resource, Mapping) else None,
        (incident.get("metric") or {}).get("labels") if isinstance(incident.get("metric"), Mapping) else None,
        metadata.get("user_labels") if isinstance(metadata, Mapping) else None,
        metadata.get("system_labels") if isinstance(metadata, Mapping) else None,
    )
    state = str(incident.get("state") or "").lower()
    if state == "closed":
        action = "closed"
    elif state == "open":
        action = policy_labels.get("sdlc_action", "opened") if kind != "alert" else "opened"
        if kind != "alert" and action not in CLOUD_ACTIONS:
            return None
    else:
        return None
    project = labels.get("project_id") or str(incident.get("scoping_project_id") or "")
    service, job = labels.get("service_name", ""), labels.get("job_name", "")
    if not service and isinstance(resource, Mapping) and resource.get("type") == "cloud_run_revision":
        # A log-based alert's notification may carry only the revision's configuration_name, which on Cloud Run is
        # its service's name.
        service = labels.get("configuration_name", "")
    if not LABEL.match(project or "-") or not (service or job):
        return None
    incident_id = str(incident.get("incident_id") or "")
    if not LABEL.match(incident_id or "-"):
        incident_id = hashlib.sha256(incident_id.encode()).hexdigest()[:32]
    revision, execution = labels.get("revision_name", ""), labels.get("execution_name", "")
    target = f"service/{service}" if service else f"job/{job}"
    if kind == "alert" or not (revision or execution):
        subject = f"{project}/{target}/incident/{incident_id}"
    else:
        subject = f"{project}/{target}/" + (f"revision/{revision}" if revision else f"execution/{execution}")
    details = {
        "project": project,
        "location": labels.get("location", ""),
        "service": service,
        "job": job,
        "revision": revision,
        "execution": execution,
        "incident_id": incident_id,
        "policy": str(incident.get("policy_name") or "")[:200],
        "condition": str(incident.get("condition_name") or "")[:200],
        "started_at": str(incident.get("started_at") or ""),
        "ended_at": str(incident.get("ended_at") or ""),
    }
    delivery = "gc-" + hashlib.sha256(f"{kind}|{action}|{subject}".encode()).hexdigest()[:32]
    return Event(
        provider=GOOGLE_CLOUD,
        type=kind,
        delivery_id=delivery,
        action=action,
        subject=subject,
        project=project,
        service=service,
        job=job,
        cloud=tuple((k, v) for k, v in details.items() if v),
    )


def cloud_ignored(payload: Mapping[str, Any]) -> dict[str, str]:
    """Why cloud_event found no event in a notification, as metadata only for the audit record: the failed check, the
    policy's sdlc_event and sdlc_action, the incident's state, its resource type, and the names (not the values) of the
    labels it carries."""
    incident = payload.get("incident")
    if not isinstance(incident, Mapping):
        return {"why": "no_incident"}
    policy = _labels(incident.get("policy_user_labels"))
    resource = incident.get("resource") if isinstance(incident.get("resource"), Mapping) else {}
    metadata = incident.get("metadata") if isinstance(incident.get("metadata"), Mapping) else {}
    metric = incident.get("metric") if isinstance(incident.get("metric"), Mapping) else {}
    names = sorted(
        {f"resource.{k}" for k in (resource.get("labels") or {}) if isinstance(k, str)}
        | {f"metric.{k}" for k in (metric.get("labels") or {}) if isinstance(k, str)}
        | {f"user.{k}" for k in (metadata.get("user_labels") or {}) if isinstance(k, str)}
        | {f"system.{k}" for k in (metadata.get("system_labels") or {}) if isinstance(k, str)}
    )
    kind, state = policy.get("sdlc_event", ""), str(incident.get("state") or "").lower()
    if kind not in CLOUD_TYPES:
        why = "not_platform_event"
    elif state not in ("open", "closed"):
        why = "state"
    elif state == "open" and kind != "alert" and policy.get("sdlc_action", "") not in CLOUD_ACTIONS:
        why = "action"
    else:
        why = "no_target"
    out = {"why": why, "sdlc_event": kind, "sdlc_action": policy.get("sdlc_action", ""), "state": state[:20],
           "resource_type": str(resource.get("type") or "")[:60], "labels": ",".join(names)[:500]}  # fmt: skip
    return {k: v for k, v in out.items() if v}


def run_name(event: Event, subscription_id: str, inputs: Mapping[str, str]) -> str:
    """The run's ID, from the event's facts and what a request added: the same facts, the same run."""
    parts = [event.facts(), subscription_id, inputs.get("repo", ""), inputs.get("feedback", "")]
    if inputs.get("revision"):  # added only when present, so the runs named before DEC-0021 keep their names
        parts.append(inputs["revision"])
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]
    return f"{subscription_id}:{digest}"


@dataclass(frozen=True)
class Match:
    subscription_id: str
    subscription: Mapping[str, Any]
    team: str
    inputs: Mapping[str, str] = field(default_factory=dict)


def _teams_of(config: Mapping[str, Any], event: Event, role: str) -> list[str]:
    """The system identity's teams whose control repository (or one of whose product repositories) the event is
    from, on the event's provider."""
    found = []
    systems = config.get("team_systems") or {}
    providers = config.get("providers") or {}
    for team in (config.get("system") or {}).get("teams") or ():
        team_systems = systems.get(team) or {}
        if role == "control_repo":
            entries = [team_systems.get("control_repo")]
        elif role == "any":
            entries = [team_systems.get("control_repo"), *(team_systems.get("repositories") or ())]
        else:
            entries = team_systems.get("repositories")
        for entry in entries or ():
            if not entry or entry["repo"].lower() != event.repository.lower():
                continue
            if (providers.get(entry["provider"]) or {}).get("system") == event.provider:
                found.append(team)
    return found


def _branch(pattern: str | None, value: str, inputs: dict[str, str]) -> bool:
    if pattern is None:
        return True
    match = re.search(pattern, value)
    if not match:
        return False
    inputs.update({k: v for k, v in match.groupdict().items() if v is not None})
    return True


def cloud_teams(config: Mapping[str, Any], event: Event) -> list[str]:
    """The system identity's teams whose `systems.google_cloud` declares the event's service or job in its project
    (and region, when the incident names one). The compiler lets one team declare each, so there is at most one."""
    found = []
    location = dict(event.cloud).get("location", "")
    systems = config.get("team_systems") or {}
    for team in (config.get("system") or {}).get("teams") or ():
        for entry in (systems.get(team) or {}).get("google_cloud") or ():
            if entry.get("project") != event.project or (location and entry.get("region") != location):
                continue
            if (event.service and event.service in (entry.get("services") or ())) or (
                event.job and event.job in (entry.get("jobs") or ())
            ):
                found.append(team)
                break
    return found


def matches(config: Mapping[str, Any], event: Event) -> list[Match]:
    """The enabled subscriptions this event starts, each for one team."""
    found = []
    for sub_id, sub in (config.get("subscriptions") or {}).items():
        wanted = sub.get("event") or {}
        if not sub.get("enabled", True) or wanted.get("provider") != event.provider or wanted.get("type") != event.type:
            continue
        actions = wanted.get("action")
        if actions and event.action not in ([actions] if isinstance(actions, str) else actions):
            continue
        if event.provider == GOOGLE_CLOUD:  # no filters: the team declaring the service or job (DEC-0030)
            inputs = {k: v for k, v in event.cloud if k != "location"}
            found.extend(Match(sub_id, sub, team, dict(inputs)) for team in cloud_teams(config, event))
            continue
        filters = sub.get("filters") or {}
        if "merged" in filters and event.merged is not filters["merged"]:
            continue
        inputs: dict[str, str] = {}
        if not _branch(filters.get("base_branch"), event.base_branch, inputs):
            continue
        if not _branch(filters.get("head_branch"), event.head_branch, inputs):
            continue
        for team in _teams_of(config, event, filters.get("repository", "")):
            found.append(Match(sub_id, sub, team, dict(inputs)))
    return found
