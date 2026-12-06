"""operations_agent: diagnoses alerts, checks deployments and finds the cause of failed rollouts and job executions,
one run per event (FR-SDLC-008 to FR-SDLC-010, DEC-0030).

Runs on its own Agent Runtime engine as the system identity (the event agents' service account), and calls tools only
through event_agent_mcp. Workflows: `alert_triage`, `alert_closed`, `deployment_check`, `deployment_failed`,
`job_failure` and `incident_confirm`."""

NAME = "operations_agent"
