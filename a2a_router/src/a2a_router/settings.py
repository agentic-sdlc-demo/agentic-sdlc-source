"""Settings from environment variables (listed in the README)."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

LOCAL = "local"


@dataclass(frozen=True)
class Settings:
    env: str
    config_source: str
    public_url: str  # the router's URL: the agent card's interface URL
    # user_agent's engine: https://<region>-aiplatform.googleapis.com/v1/projects/.../reasoningEngines/<id>
    agent_url: str
    agent_auth: str = "google"  # or none, against a local runtime only
    store_bucket: str = ""  # tasks and conversations under a2a/ of the artifact bucket
    store_dir: Path | None = None  # or a folder, in the local environment only
    sdlc_ui_url: str = ""  # links to long documents in sdlc_ui
    config_refresh_seconds: float = 30.0

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        e = os.environ if environ is None else environ
        env = e.get("SDLC_ENV", LOCAL)
        missing = [k for k in ("CONFIG_SOURCE", "PUBLIC_URL", "AGENT_URL") if not e.get(k)]
        if missing:
            raise SystemExit(f"{', '.join(missing)} must be set (fail closed)")
        if not e.get("STORE_BUCKET") and not (e.get("STORE_DIR") and env == LOCAL):
            raise SystemExit("STORE_BUCKET must be set (STORE_DIR in the local environment only; fail closed)")
        auth = e.get("AGENT_AUTH", "google")
        if auth not in ("google", "none") or (auth == "none" and env != LOCAL):
            raise SystemExit("AGENT_AUTH must be google, or none in the local environment (fail closed)")
        return cls(
            env=env,
            config_source=e["CONFIG_SOURCE"],
            public_url=e["PUBLIC_URL"].rstrip("/"),
            agent_url=e["AGENT_URL"].rstrip("/"),
            agent_auth=auth,
            store_bucket=e.get("STORE_BUCKET", ""),
            store_dir=Path(e["STORE_DIR"]) if e.get("STORE_DIR") and not e.get("STORE_BUCKET") else None,
            sdlc_ui_url=(e.get("SDLC_UI_URL") or "").rstrip("/"),
            config_refresh_seconds=float(e.get("CONFIG_REFRESH_SECONDS", "30")),
        )
