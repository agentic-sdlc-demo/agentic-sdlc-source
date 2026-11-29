# ci_workflow_agent

Implements merged features and reviews pull requests, one run per event or request
([component](../../spec/components/ci-workflow-agent.md), [DEC-0015](../../spec/decisions/DEC-0015.md),
[DEC-0018](../../spec/decisions/DEC-0018.md)). An ADK graph workflow on the event agents' own Agent Runtime
deployment, acting as the system identity and calling tools only through event_agent_mcp.

The event gateway creates the run's session with its team, subscription, run ID, workflow, inputs and event in the
state (`runtime.py` refuses anything else), then sends the event as the message. The run follows the state:

- `implement` (`ci_implement`: a feature's pull request merged into main; inputs `control_id`, `repo` and, for a
  revision, `feedback`): `implementation` writes the change with tests and builds it with `workspace_run` on
  `agentic-sdlc/feature/<control-id>`; when ready, `implementation_open_pull_request` opens it into the target
  repository's default branch (a revision updates the open one); when blocked, the reason is commented on the
  feature's pull request.
- `security_review` and `quality_review` (`ci_security_review`, `ci_quality_review`: a pull request opened or
  updated): `review-security-code` or `review-quality-code` reviews the run's pull request with its CI checks and the
  feature's design, plan and stories; the findings are posted as a comment-only review (`pull_request_review`) and
  raised with `finding_task`.

Every call to event_agent_mcp carries the run (`X-SDLC-Team`, `X-SDLC-Subscription`, `X-SDLC-Run-Id`, the event)
and the runtime's ID token; the server checks approvals and allows only the subscription's writes.

Build and test from this folder: `uv run pytest`.

| Variable | Default | Meaning |
|---|---|---|
| `SDLC_MCP_URL` | `http://127.0.0.1:8081/mcp` | event_agent_mcp |
| `SDLC_MCP_AUDIENCE` | the URL without `/mcp` | Audience of the runtime's ID token |
| `SDLC_CALLER_AUTH` | `id_token` | `none` only against a local event_agent_mcp |
| `SDLC_AGENT_MODEL`, `SDLC_REVIEW_MODEL` | `gemini-3.8-flash`, `gemini-3.5-flash` | Drafting and reviewing models |
| `SDLC_MODEL_LOCATION` | `eu` | Vertex AI location of the models |
| `SDLC_SKILLS_DIR` | packaged, else the repository's `skills/` | Skills |
