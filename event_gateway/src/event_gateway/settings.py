"""Settings from environment variables (listed in the README)."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

LOCAL = "local"
JOB = re.compile(r"^projects/[^/]+/locations/[^/]+/jobs/[^/]+$")


def token_variable(provider: str) -> str:
    """The environment variable holding a provider's system connection token: SYSTEM_TOKEN_<PROVIDER>. The gateway
    reads pull requests with it for simulated events (DEC-0016)."""
    return "SYSTEM_TOKEN_" + re.sub(r"[^A-Za-z0-9]", "_", provider).upper()


def secret_variable(provider: str) -> str:
    """The environment variable holding a provider's webhook secret: WEBHOOK_SECRET_<PROVIDER>."""
    return "WEBHOOK_SECRET_" + re.sub(r"[^A-Za-z0-9]", "_", provider).upper()


AGENTS = ("ci_workflow_agent", "operations_agent")


def agent_urls(value: str, single: str = "") -> dict[str, str]:
    """`AGENT_URLS`: `<agent>=<engine URL>` pairs separated by commas (DEC-0030). `AGENT_URL`, the one engine before,
    is ci_workflow_agent's when AGENT_URLS does not name it."""
    found: dict[str, str] = {}
    for pair in (p.strip() for p in value.split(",") if p.strip()):
        agent, sep, url = pair.partition("=")
        agent, url = agent.strip(), url.strip().rstrip("/")
        if not sep or agent not in AGENTS or not url.startswith(("https://", "http://")):
            raise SystemExit(f"AGENT_URLS: {pair!r} is not <agent>=<engine URL> with an agent of {', '.join(AGENTS)}")
        found[agent] = url
    if single and "ci_workflow_agent" not in found:
        found["ci_workflow_agent"] = single.rstrip("/")
    return found


@dataclass(frozen=True)
class Settings:
    env: str
    config_source: str
    public_url: str
    # Deliveries and runs: a bucket (create-if-absent objects under events/), or a folder in the local environment.
    events_bucket: str = ""
    events_dir: Path | None = None
    # Hand-off (DEC-0019): `job` starts an execution of the event runner job `runner_job` per run; `inline` runs it in
    # this process (local environment only). Cloud Tasks are not used.
    tasks_mode: str = "job"
    runner_job: str = ""
    max_runs_per_team: int = 5
    # Each event agent's Agent Runtime engine (DEC-0030), by agent:
    # https://<region>-aiplatform.googleapis.com/v1/projects/.../reasoningEngines/<id>
    agent_urls: Mapping[str, str] = field(default_factory=dict)
    agent_auth: str = "google"  # or none, in the local environment only
    config_refresh_seconds: float = 30.0
    max_body_bytes: int = 1_000_000
    secrets: Mapping[str, str] = field(default_factory=dict, repr=False)

    def system_token(self, provider: str) -> str | None:
        return self.secrets.get(token_variable(provider)) or None

    def webhook_secret(self, provider: str) -> bytes | None:
        value = self.secrets.get(secret_variable(provider))
        return value.encode() if value else None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        e = os.environ if environ is None else environ
        env = e.get("SDLC_ENV", LOCAL)
        missing = [k for k in ("CONFIG_SOURCE", "PUBLIC_URL") if not e.get(k)]
        if not e.get("AGENT_URLS") and not e.get("AGENT_URL"):
            missing.append("AGENT_URLS (or AGENT_URL)")
        if missing:
            raise SystemExit(f"{', '.join(missing)} must be set (fail closed)")
        if not e.get("EVENTS_BUCKET") and not (e.get("EVENTS_DIR") and env == LOCAL):
            raise SystemExit("EVENTS_BUCKET must be set (EVENTS_DIR in the local environment only; fail closed)")
        mode = e.get("TASKS_MODE", "job")
        if mode == "job" and not JOB.match(e.get("RUNNER_JOB", "")):
            raise SystemExit("RUNNER_JOB (projects/<p>/locations/<r>/jobs/<name>) must be set")
        if mode not in ("job", "inline") or (mode == "inline" and env != LOCAL):
            raise SystemExit("TASKS_MODE must be job, or inline in the local environment (fail closed)")
        auth = e.get("AGENT_AUTH", "google")
        if auth not in ("google", "none") or (auth == "none" and env != LOCAL):
            raise SystemExit("AGENT_AUTH must be google, or none in the local environment (fail closed)")
        return cls(
            env=env,
            config_source=e["CONFIG_SOURCE"],
            public_url=e["PUBLIC_URL"].rstrip("/"),
            events_bucket=e.get("EVENTS_BUCKET", ""),
            events_dir=Path(e["EVENTS_DIR"]) if e.get("EVENTS_DIR") and not e.get("EVENTS_BUCKET") else None,
            tasks_mode=mode,
            runner_job=e.get("RUNNER_JOB", ""),
            max_runs_per_team=int(e.get("MAX_RUNS_PER_TEAM", "5")),
            agent_urls=agent_urls(e.get("AGENT_URLS", ""), e.get("AGENT_URL", "")),
            agent_auth=auth,
            config_refresh_seconds=float(e.get("CONFIG_REFRESH_SECONDS", "30")),
            secrets={k: v for k, v in e.items() if k.startswith(("WEBHOOK_SECRET_", "SYSTEM_TOKEN_")) and v},
        )
