"""ci_workflow_agent: implements approved plans and reviews pull requests, one run per event (DEC-0007, DEC-0015,
DEC-0018).

Runs on the event agents' own Agent Runtime deployment as the system identity, and calls tools only through
event_agent_mcp. Workflows: `implement`, `security_review` and `quality_review`."""

NAME = "ci_workflow_agent"
