# operations_agent

The event-based agent for deployments, alerts, log analysis, incidents and bugs
([component](../../spec/components/operations-agent.md)). **Not built yet**: this folder is a skeleton that logs and
exits; the agent is planned for phase 6 of the [implementation plan](../../docs/plans/implementation-plan.md).

## Planned architecture

```mermaid
flowchart LR
  CL[Cloud Logging / Monitoring alerts] --> GW[event_gateway]
  CD[Deployment events] --> GW
  GW -- "event-runner job" --> OA[operations_agent<br/>event agents' engine]
  OA -- MCP --> EM[event_agent_mcp]
  EM --> JI[Jira: incidents, bugs]
```

It will run on the event agents' Agent Runtime engine next to ci_workflow_agent, as the system identity, started by
subscriptions with `agent: operations_agent`; first for the platform's own services in development, Jira only, with
no pre-approved runbooks.

## Today

| Variable | Default | Meaning |
|---|---|---|
| `LOG_LEVEL` | `INFO` | Minimum log level |

```sh
cd event_based_agents/operations_agent && uv run pytest
uv run sdlc-operations-agent      # logs that there is nothing to do yet
```

Nothing of it is deployed.
