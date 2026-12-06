"""Receives, verifies, deduplicates and triages events, and starts unattended runs (FR-TRIG-001, FR-TRIG-004,
FR-IDN-004, NFR-OBS-003, DEC-0015).

- `POST /webhooks/github`: public. The signature is checked first; an unverified delivery is refused and audited
  before its body is read further. A verified delivery is matched against the subscriptions of the active
  configuration (only the system identity's teams); a match claims the delivery (create-if-absent, so a redelivery
  starts nothing) and queues one task per matched subscription; the answer is immediate.
- `POST /webhooks/google_cloud` (DEC-0030): public. Cloud Monitoring's webhook channel proves itself with basic
  authentication, whose password is `WEBHOOK_SECRET_GOOGLE_CLOUD`; the incident becomes a `google_cloud` event for
  the team that declares its service or job (triage.cloud_event), then takes the GitHub webhook's path. A
  subscription's `delay_minutes` makes the event runner wait before it calls the agent.
- `GET /simulate` and `POST /simulate` (FR-TRIG-006, DEC-0016): sdlc_ui only, for a member of a team the
  environment allows to simulate. The pull request's facts are read from the provider, and the event then takes the
  same path as a verified webhook, marked `simulated` with the user who sent it (simulate.py).
- Runs are handed to executions of the event runner, a Cloud Run job from this image (`sdlc-event-gateway run-job`,
  DEC-0019; Cloud Tasks are not used). An execution starts the run on the event agents' Agent Runtime and follows it
  to its end (runs.py). When an implementation run opened or revised a pull request, the reviews of its new commit
  follow, as the webhook will start them (DEC-0018). At most `MAX_RUNS_PER_TEAM` runs of a team are in progress.
- `/a2a` (DEC-0018): A2A 1.0 JSON-RPC for runs a declared requester (user_agent) asks for one of its users: the
  implementation of a merged feature, the reviews of an open pull request, or the Jira issue of an incident or bug
  record merged on the control repository (requests.py). The agent card is at
  `/a2a/.well-known/agent-card.json`.

Every run is named by its event's facts (triage.run_name) and claimed once, so a webhook, a simulation and a request
for the same merge or commit start one run. A subscription with a `repo` input is started once per target repository
with a plan in the merged feature.

Every delivery received, matched, ignored, duplicated or rejected is audited with its metadata; payloads and
secrets never are.
"""

import asyncio
import re
import time
from dataclasses import replace
from typing import Any

from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from sdlc_config_store import ConfigStore, ConfigUnavailable, source_from_url
from sdlc_connectors import ConnectorError, Credential, repository
from sdlc_directory import memberships
from sdlc_identity import GoogleTokens, Identity
from sdlc_logging import audit
from sdlc_service import health_routes
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from event_gateway import requests as a2a
from event_gateway.runs import Credentials, InlineQueue, JobQueue, Queue, Runner, task_id
from event_gateway.settings import Settings
from event_gateway.simulate import Refused, build_event, delivery_id, options, simulating_user, why_not
from event_gateway.simulate import allowed_teams as simulation_teams
from event_gateway.store import DirStore, EventStore, GcsStore
from event_gateway.triage import (
    GITHUB,
    GOOGLE_CLOUD,
    Event,
    Match,
    cloud_event,
    cloud_ignored,
    github_event,
    matches,
    run_name,
    verify_basic,
    verify_github,
)

REVIEW_WORKFLOWS = ("security_review", "quality_review")
STALE_SECONDS = 100 * 60  # an execution and its retries end well within this


class Busy(Exception):
    """The team has its most runs in progress."""


SERVICE = "event_gateway"
DEFAULT_PORT = 8084


class Gateway:
    def __init__(
        self,
        settings: Settings,
        config: ConfigStore,
        store: EventStore,
        runner: Runner,
        queue: Queue,
        tokens: GoogleTokens,
    ) -> None:
        self.settings, self.config, self.store, self.runner, self.queue, self.tokens = (
            settings,
            config,
            store,
            runner,
            queue,
            tokens,
        )
        self.provider_client = None  # tests give a faked provider's httpx.Client

    async def github(self, request: Request) -> JSONResponse:
        event_type = request.headers.get("x-github-event", "")
        delivery = request.headers.get("x-github-delivery", "")
        fields = {"provider": GITHUB, "event_type": event_type[:60], "delivery_id": delivery[:100]}
        body = await request.body()
        if len(body) > self.settings.max_body_bytes:
            audit("event.rejected", reason="too_large", **fields)
            return JSONResponse({"error": "too_large"}, 413)
        if not verify_github(self.settings.webhook_secret(GITHUB), body, request.headers.get("x-hub-signature-256")):
            audit("event.rejected", reason="bad_signature", **fields)
            return JSONResponse({"error": "unauthorized"}, 401)
        if not delivery or not event_type:
            audit("event.rejected", reason="no_delivery", **fields)
            return JSONResponse({"error": "bad_request"}, 400)
        try:
            payload = await request.json()
        except ValueError:
            audit("event.rejected", reason="not_json", **fields)
            return JSONResponse({"error": "bad_request"}, 400)
        event = github_event(event_type, delivery, payload if isinstance(payload, dict) else {})
        fields |= event.metadata()
        try:
            bundle = await self.config.acurrent()
        except ConfigUnavailable:
            audit("event.rejected", reason="config_unavailable", **fields)
            return JSONResponse({"error": "unavailable"}, 503)  # the provider redelivers later
        found = matches(bundle.config, event)
        if not found:
            audit("event.ignored", config_version=bundle.version, **fields)
            return JSONResponse({"matched": 0}, 202)
        return await self.dispatch(event, found, bundle, fields)

    async def google_cloud(self, request: Request) -> JSONResponse:
        """A Cloud Monitoring incident (DEC-0030). Anything that is not a declared operations event is acknowledged
        and ignored, so Monitoring does not retry it."""
        fields: dict[str, Any] = {"provider": GOOGLE_CLOUD}
        body = await request.body()
        if len(body) > self.settings.max_body_bytes:
            audit("event.rejected", reason="too_large", **fields)
            return JSONResponse({"error": "too_large"}, 413)
        if not verify_basic(self.settings.webhook_secret(GOOGLE_CLOUD), request.headers.get("authorization")):
            audit("event.rejected", reason="bad_credentials", **fields)
            return JSONResponse({"error": "unauthorized"}, 401)
        try:
            payload = await request.json()
        except ValueError:
            audit("event.rejected", reason="not_json", **fields)
            return JSONResponse({"error": "bad_request"}, 400)
        event = cloud_event(payload if isinstance(payload, dict) else {})
        if event is None:
            audit(
                "event.ignored",
                reason="not_declared",
                **fields,
                **cloud_ignored(payload if isinstance(payload, dict) else {}),
            )
            return JSONResponse({"matched": 0}, 202)
        fields |= event.metadata()
        try:
            bundle = await self.config.acurrent()
        except ConfigUnavailable:
            audit("event.rejected", reason="config_unavailable", **fields)
            return JSONResponse({"error": "unavailable"}, 503)  # Monitoring retries a failed delivery
        found = matches(bundle.config, event)
        if not found:
            audit("event.ignored", config_version=bundle.version, **fields)
            return JSONResponse({"matched": 0}, 202)
        return await self.dispatch(event, found, bundle, fields)

    async def dispatch(
        self, event: Event, found: list[Match], bundle, fields: dict[str, Any], extra: dict[str, Any] | None = None
    ) -> JSONResponse:
        """Claims the delivery once and queues its runs; a webhook and a simulation both end here."""
        delivery = event.delivery_id
        claim = {"received": _now(), "matched": [m.subscription_id for m in found], **(extra or {})}
        if not await self.store.claim(f"deliveries/{event.provider}/{task_id(delivery, 'delivery')}.json", claim):
            audit("event.duplicate", config_version=bundle.version, **fields)
            return JSONResponse({"matched": len(found), "duplicate": True, "delivery_id": delivery}, 200)
        try:
            runs = await self.queue_runs(event, found, bundle, fields, extra)
        except Busy as exc:
            await self.store.delete(f"deliveries/{event.provider}/{task_id(delivery, 'delivery')}.json")
            return JSONResponse({"error": "busy", "message": f"team {exc} has its most runs in progress"}, 429)
        except Exception:
            await self.store.delete(f"deliveries/{event.provider}/{task_id(delivery, 'delivery')}.json")
            return JSONResponse({"error": "unavailable"}, 503)  # the provider redelivers later
        return JSONResponse({"matched": len(found), "delivery_id": delivery, "runs": len(runs)}, 202)

    async def queue_runs(
        self, event: Event, found: list[Match], bundle, fields: dict[str, Any], extra: dict[str, Any] | None = None
    ) -> list[str]:
        """Queues one run per match (per target repository for a subscription with a `repo` input), each named by
        the event's facts and claimed once; returns every run's ID, new or not."""
        received, runs = _now(), []
        for match in [m for found_one in found for m in await self.expand(bundle.config, event, found_one)]:
            run = run_name(event, match.subscription_id, match.inputs)
            runs.append(run)
            job = {
                "subscription": match.subscription_id,
                "agent": match.subscription.get("agent"),
                "workflow": match.subscription.get("workflow"),
                "team": match.team,
                "inputs": dict(match.inputs),
                "minutes": (match.subscription.get("limits") or {}).get("minutes", 25),
                "run_id": run,
                **(
                    {"not_before": time.time() + 60 * int(match.subscription["delay_minutes"])}
                    if match.subscription.get("delay_minutes")
                    else {}
                ),
                "event": {**event.metadata(), "actor": event.actor, "received": received, **(extra or {})},
                "config_version": bundle.version,
            }
            claim = f"claims/{task_id(run, 'run')}.json"
            if await self.store.read(claim):
                audit("run.duplicate", subscription=match.subscription_id, team=match.team, run_id=run, **fields)
                continue
            if await self.in_progress(match.team) >= self.settings.max_runs_per_team:
                audit("run.busy", subscription=match.subscription_id, team=match.team, run_id=run, **fields)
                raise Busy(match.team)
            if not await self.store.claim(claim, {"received": received}):
                audit("run.duplicate", subscription=match.subscription_id, team=match.team, run_id=run, **fields)
                continue
            active = f"active/{match.team}/{task_id(run, 'run')}.json"
            await self.store.write(active, {"since": time.time(), "run_id": run})
            try:
                queued = await self.queue.enqueue(task_id(run, "task"), job)
            except Exception:
                # nothing started: the claim goes, so the next request or delivery can start it
                await self.store.delete(claim)
                await self.store.delete(active)
                audit("run.start_failed", subscription=match.subscription_id, team=match.team, run_id=run, **fields)
                raise
            audit(
                "event.matched",
                subscription=match.subscription_id,
                team=match.team,
                run_id=run,
                queued=queued,
                config_version=bundle.version,
                **fields,
            )
        return runs

    async def in_progress(self, team: str) -> int:
        """The team's runs started and not yet ended (an entry older than an execution's longest life is ended)."""
        count = 0
        for name in await self.store.names(f"active/{team}"):
            found = await self.store.read(name) or {}
            if time.time() - float(found.get("since") or 0) < STALE_SECONDS:
                count += 1
        return count

    async def expand(self, config, event: Event, match: Match) -> list[Match]:
        """A subscription with a `repo` input runs once per target repository: the plans in the merged feature's
        folder on the control repository, or the one repository a request named."""
        sub = match.subscription
        if "repo" not in (sub.get("inputs") or ()) or not match.inputs.get("control_id"):
            return [match]
        systems = (config.get("team_systems") or {}).get(match.team) or {}
        products = systems.get("repositories") or []
        if match.inputs.get("repo"):
            wanted = match.inputs["repo"].lower()
            entry = next(
                (r for r in products if wanted in (r["repo"].lower(), r["repo"].rsplit("/", 1)[-1].lower())), None
            )
            return (
                [Match(match.subscription_id, sub, match.team, {**match.inputs, "repo": entry["repo"]})]
                if entry
                else []
            )
        names = await self._plans(config, systems.get("control_repo"), match.inputs["control_id"], event)
        return [
            Match(match.subscription_id, sub, match.team, {**match.inputs, "repo": r["repo"]})
            for r in products
            if r["repo"].rsplit("/", 1)[-1].lower() in names
        ]

    async def _plans(self, config, control: dict | None, control_id: str, event: Event) -> set[str]:
        """The repository names of `features/<id>/plan-<name>.md` at the merge, read with the machine user."""
        if not control:
            return set()
        provider = (config.get("providers") or {}).get(control["provider"]) or {}
        token = self.settings.system_token(control["provider"])
        if not token:
            return set()
        account = ((config.get("system") or {}).get("machine_users") or {}).get(control["provider"])
        client = repository(
            provider.get("system", ""),
            provider.get("edition", ""),
            control.get("base_url") or provider.get("base_url") or "",
            control["repo"],
            Credential(token, account),
            self.provider_client,
        )
        ref = event.merge_commit or control.get("branch", "main")
        try:
            entries = await asyncio.to_thread(client.list_dir, f"features/{control_id}", ref)
        except ConnectorError:
            return set()
        return {
            e["name"][len("plan-") : -len(".md")].lower()
            for e in entries
            if e["name"].startswith("plan-") and e["name"].endswith(".md")
        }

    async def request(self, identity: Identity, origin: str, data: dict[str, Any]) -> list[str]:
        """A run a declared requester asked for one of its users (DEC-0018): checked like a simulated event, then
        queued like a webhook. Returns the runs' IDs, or raises requests.Refused."""
        skill, repo, number, inputs = a2a.check_request(data)
        try:
            bundle = await self.config.acurrent()
        except ConfigUnavailable:
            raise a2a.Refused("unavailable", "the configuration is not available; try again") from None
        config = bundle.config
        subs = {
            k: v
            for k, v in (config.get("subscriptions") or {}).items()
            if v.get("enabled", True)
            and v.get("workflow") in a2a.SKILLS[skill]
            and identity.surface in (v.get("requesters") or ())
        }
        if not subs:
            raise a2a.Refused("not_requestable", f"no subscription for {skill} lists {identity.surface} as a requester")
        mine = memberships(config, identity.email).teams
        teams = [
            t
            for t in (config.get("system") or {}).get("teams") or ()
            if t in mine and repo.lower() in (r.lower() for r in _team_repositories(config, t))
        ]
        fields = {"user_id": identity.user_id, "surface": identity.surface, "origin_surface": origin, "skill": skill}
        if not teams:
            audit("request.denied", reason="not_your_team", **fields)
            raise a2a.Refused("forbidden", f"{repo} is not a repository of one of your teams the event agents act for")
        team, first = teams[0], next(iter(subs.values()))
        form = {"repository": repo, "number": number, "action": a2a.ACTIONS[skill]}
        try:
            event = await build_event(
                config, team, first, form, self.settings.system_token, self.provider_client, prefix="a2a"
            )
        except Refused as exc:
            raise a2a.Refused(exc.code, exc.message) from None
        if skill in ("implement", "confirm") and event.actor.lower() in _system_accounts(config, team):
            raise a2a.Refused("not_approved", f"{event.subject} was merged by a system account, not a person")
        found = [m for m in matches(config, event) if m.subscription_id in subs and m.team == team]
        if not found:
            raise a2a.Refused("no_match", why_not(first, event))
        found = [
            Match(
                m.subscription_id,
                m.subscription,
                m.team,
                {**m.inputs, **{k: v for k, v in inputs.items() if k in (m.subscription.get("inputs") or ())}},
            )
            for m in found
        ]
        extra = {"requested": True, "requested_by": identity.user_id, "origin_surface": origin}
        audit("event.requested", config_version=bundle.version, **event.metadata(), **fields)
        try:
            runs = await self.queue_runs(event, found, bundle, {**event.metadata(), **fields}, extra)
        except Busy:
            raise a2a.Refused("busy", f"team {team} has its most runs in progress; ask again when one ends") from None
        except Exception:
            raise a2a.Refused("unavailable", "the run could not be started; try again") from None
        if not runs:
            raise a2a.Refused("no_match", "the merged feature has no plan for a target repository of the team")
        return runs

    async def simulation_options(self, request: Request) -> JSONResponse:
        try:
            bundle = await self.config.acurrent()
        except ConfigUnavailable:
            return JSONResponse({"error": "unavailable"}, 503)
        try:
            identity = await self._simulating_user(request, bundle.config)
        except Refused as exc:
            audit("simulation.denied", reason=exc.message if exc.status == 401 else exc.code)
            return JSONResponse({"error": exc.code}, exc.status)
        return JSONResponse(options(bundle.config, identity.email))

    async def simulate(self, request: Request) -> JSONResponse:
        try:
            bundle = await self.config.acurrent()
        except ConfigUnavailable:
            return JSONResponse({"error": "unavailable"}, 503)
        try:
            identity = await self._simulating_user(request, bundle.config)
        except Refused as exc:
            audit("simulation.denied", reason=exc.message if exc.status == 401 else exc.code)
            return JSONResponse({"error": exc.code}, exc.status)
        try:
            form = await request.json()
        except ValueError:
            form = None
        if not isinstance(form, dict):
            return JSONResponse({"error": "bad_request", "message": "send a JSON object"}, 400)
        team, sub_id = str(form.get("team") or ""), str(form.get("subscription") or "")
        fields = {"team": team[:60], "subscription": sub_id[:60], "user_id": identity.user_id}
        if team not in simulation_teams(bundle.config, identity.email):
            audit("simulation.denied", reason="team_not_allowed", **fields)
            message = "simulated events are not allowed for this team here, or you are not one of its members"
            return JSONResponse({"error": "forbidden", "message": message}, 403)
        sub = (bundle.config.get("subscriptions") or {}).get(sub_id)
        if not sub or not sub.get("enabled", True):
            return JSONResponse({"error": "not_found", "message": f"no enabled subscription {sub_id!r}"}, 404)
        try:
            event = await build_event(bundle.config, team, sub, form, self.settings.system_token, self.provider_client)
        except Refused as exc:
            audit("simulation.refused", reason=exc.code, **fields)
            return JSONResponse({"error": exc.code, "message": exc.message}, exc.status)
        # One subscription per simulation: its delivery is that subscription's alone, or simulating the security review
        # of a commit would leave its quality review a duplicate. A webhook and a simulation still start a run once.
        event = replace(event, delivery_id=delivery_id(event.delivery_id, team, sub_id))
        fields |= event.metadata()
        found = [m for m in matches(bundle.config, event) if m.subscription_id == sub_id and m.team == team]
        if not found:
            audit("simulation.ignored", config_version=bundle.version, **fields)
            return JSONResponse({"error": "no_match", "message": why_not(sub, event)}, 422)
        audit("event.simulated", config_version=bundle.version, **fields)
        extra = {"simulated": True, "simulated_by": identity.user_id}
        matched = {**event.metadata(), "user_id": identity.user_id, "simulated": True}  # team and subscription per run
        return await self.dispatch(event, found, bundle, matched, extra)

    async def _simulating_user(self, request: Request, config):
        return await simulating_user(
            request.headers, config, self.tokens, env=self.settings.env, audience=self.settings.public_url
        )

    async def start(self, job: dict[str, Any]) -> dict[str, Any]:
        """One run, in an execution of the event runner (or in process, locally): it ends the team's entry of runs in
        progress however it ends."""
        try:
            return await self._start(job)
        finally:
            await self._end(job)

    async def _end(self, job: dict[str, Any]) -> None:
        await self.store.delete(f"active/{job.get('team')}/{task_id(str(job.get('run_id')), 'run')}.json")

    async def _start(self, job: dict[str, Any]) -> dict[str, Any]:
        fields = {"run_id": job.get("run_id"), "subscription": job.get("subscription"), "team": job.get("team")}
        fields |= {k: v for k, v in (job.get("event") or {}).items() if k != "actor"}
        bundle = await self.config.acurrent()
        sub = (bundle.config.get("subscriptions") or {}).get(job.get("subscription") or "")
        teams = (bundle.config.get("system") or {}).get("teams") or ()
        if not sub or not sub.get("enabled", True) or job.get("team") not in teams:
            audit("run.skipped", reason="no_longer_declared", config_version=bundle.version, **fields)
            return {"status": "skipped"}
        if not self.runner.has_agent(str(job.get("agent") or "")):
            audit("run.skipped", reason="no_engine", agent=job.get("agent"), **fields)
            return {"status": "skipped"}
        wait = float(job.get("not_before") or 0) - time.time()
        if wait > 0:  # delay_minutes (DEC-0030): a retried execution waits only for what is left
            audit("run.waiting", seconds=int(wait), **fields)
            await asyncio.sleep(wait)
        audit("run.started", agent=job.get("agent"), workflow=job.get("workflow"), **fields)
        result = await self.runner.run(job)  # an exception fails the execution, and the job retries it
        audit("run.finished", status=result["status"], events=result["events"], **fields)
        if job.get("workflow") == "implement":
            await self._end(job)  # this run has ended: its reviews count, not it
            await self.follow_on(job, result.get("result") or {}, bundle)
        return {k: v for k, v in result.items() if k != "result"}

    async def follow_on(self, job: dict[str, Any], result: dict[str, Any], bundle) -> None:
        """An implementation that opened or revised a pull request: the reviews of its new commit, as the webhook
        would start them (DEC-0018). A failure here is audited and changes nothing of the finished run."""
        pr = result.get("pull_request") or {}
        number = pr.get("pull_request") or pr.get("number") if isinstance(pr, dict) else None
        if result.get("status") not in ("done", "revised") or not isinstance(number, int) or not result.get("repo"):
            return
        config, team = bundle.config, job["team"]
        subs = [
            s
            for s in (config.get("subscriptions") or {}).values()
            if s.get("workflow") in REVIEW_WORKFLOWS and s.get("enabled", True)
        ]
        if not subs:
            return
        action = "opened" if result["status"] == "done" else "synchronize"
        form = {"repository": result["repo"], "number": number, "action": action}
        fields = {"after_run": job.get("run_id")}
        try:
            event = await build_event(
                config, team, subs[0], form, self.settings.system_token, self.provider_client, prefix="run"
            )
            found = [
                m
                for m in matches(config, event)
                if m.subscription.get("workflow") in REVIEW_WORKFLOWS and m.team == team
            ]
            runs = await self.queue_runs(event, found, bundle, {**event.metadata(), **fields}, dict(fields))
            audit("run.follow_on", reviews=len(runs), **fields)
        except Refused as exc:
            audit("run.follow_on_failed", reason=exc.code, **fields)
        except Busy:
            audit("run.follow_on_failed", reason="busy", **fields)
        except Exception:  # the run is done; a review that did not start is asked for again in chat
            audit("run.follow_on_failed", reason="not_started", **fields)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _team_repositories(config, team: str) -> list[str]:
    systems = (config.get("team_systems") or {}).get(team) or {}
    control = systems.get("control_repo")
    return [*([control["repo"]] if control else []), *(r["repo"] for r in systems.get("repositories") or ())]


def _system_accounts(config, team: str) -> set[str]:
    control = ((config.get("team_systems") or {}).get(team) or {}).get("control_repo") or {}
    machines = ((config.get("system") or {}).get("machine_users") or {}).values()
    return {a.lower() for a in [*(control.get("system_accounts") or ()), *machines]}


def create_gateway(settings: Settings, **overrides) -> Gateway:
    """The service's parts, built from settings; tests replace some of them."""
    store = overrides.pop("store", None) or (
        GcsStore(settings.events_bucket) if settings.events_bucket else DirStore(settings.events_dir)
    )
    credentials = Credentials()
    runner = overrides.pop("runner", None) or Runner(
        settings.agent_urls, store, credentials if settings.agent_auth == "google" else None
    )
    queue = overrides.pop("queue", None) or (
        None if settings.tasks_mode == "inline" else JobQueue(settings.runner_job, store, credentials)
    )
    parts = {
        "config": ConfigStore(source_from_url(settings.config_source), settings.env, settings.config_refresh_seconds),
        "tokens": GoogleTokens(),
        **overrides,
    }
    gateway = Gateway(settings, store=store, runner=runner, queue=queue, **parts)
    if gateway.queue is None:
        gateway.queue = InlineQueue(gateway.start)
    return gateway


RUN_JOB = re.compile(r"^jobs/[A-Za-z0-9_-]{1,400}\.json$")


async def run_job(gateway: Gateway, name: str) -> int:
    """One execution of the event runner: the run written under `events/<name>`, to its end. A non-zero exit makes
    Cloud Run retry the execution, which continues the same session."""
    if not RUN_JOB.match(name):
        audit("run.denied", reason="not_a_job")
        return 2
    job = await gateway.store.read(name)
    if not job:
        audit("run.denied", reason="no_such_job")
        return 2
    result = await gateway.start(job)
    return 0 if result.get("status") in ("done", "skipped") else 1


def create_app(settings: Settings | None = None, gateway: Gateway | None = None) -> Starlette:
    """The ASGI app. Without a gateway it loads the active configuration first, and refuses to start when no verified
    bundle can be loaded (FR-CFG-001)."""
    if gateway is None:
        gateway = create_gateway(settings or Settings.from_env())
        gateway.config.load()
    card = a2a.agent_card(gateway.settings.public_url)
    tasks = a2a.GatewayTaskStore(gateway.store)
    handler = DefaultRequestHandler(
        agent_executor=a2a.RequestExecutor(gateway, tasks), task_store=tasks, agent_card=card
    )
    routes = health_routes(SERVICE) + [
        Route("/webhooks/github", gateway.github, methods=["POST"]),
        Route("/webhooks/google_cloud", gateway.google_cloud, methods=["POST"]),
        Route("/simulate", gateway.simulation_options, methods=["GET"]),
        Route("/simulate", gateway.simulate, methods=["POST"]),
        *create_agent_card_routes(card, card_url=f"{a2a.PATH}/.well-known/agent-card.json"),
        *create_jsonrpc_routes(handler, f"{a2a.PATH}/", context_builder=a2a.VerifiedRequester()),
    ]
    audiences = [gateway.settings.public_url, f"{gateway.settings.public_url}{a2a.PATH}"]
    middleware = [
        Middleware(
            a2a.RequireRequester,
            config=gateway.config,
            tokens=gateway.tokens,
            env=gateway.settings.env,
            audiences=audiences,
        )
    ]
    app = Starlette(routes=routes, middleware=middleware)
    app.state.gateway = gateway
    return app
