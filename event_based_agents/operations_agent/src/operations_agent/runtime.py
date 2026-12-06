"""The Agent Runtime application of operations_agent (DEC-0030): only the event gateway's runs, as the user `system`
(sdlc_adk.event_runs.EventRunApp)."""

from typing import TYPE_CHECKING

from sdlc_adk.event_runs import EventRunApp, Refused, resumable_app

if TYPE_CHECKING:
    from google.adk.apps import App

__all__ = ["EventRunApp", "Refused", "adk_app", "create_app"]


def adk_app(root) -> "App":
    """Resumable, so a retried task continues the run from where it stopped."""
    return resumable_app("operations_agent", root)


def create_app() -> EventRunApp:
    from operations_agent.agent import build_agent

    return EventRunApp(app=adk_app(build_agent()))
