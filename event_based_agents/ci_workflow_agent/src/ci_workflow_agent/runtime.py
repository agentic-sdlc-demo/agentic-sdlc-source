"""The Agent Runtime application of ci_workflow_agent (DEC-0007, DEC-0015): only the event gateway's runs, as the
user `system` (sdlc_adk.event_runs.EventRunApp)."""

from typing import TYPE_CHECKING

from sdlc_adk.event_runs import EventRunApp, Refused, resumable_app

if TYPE_CHECKING:
    from google.adk.apps import App

CiWorkflowApp = EventRunApp

__all__ = ["CiWorkflowApp", "Refused", "adk_app", "create_app"]


def adk_app(root) -> "App":
    """Resumable, so a retried task continues the run from where it stopped."""
    return resumable_app("ci_workflow_agent", root)


def create_app() -> EventRunApp:
    from ci_workflow_agent.agent import build_agent

    return EventRunApp(app=adk_app(build_agent()))
