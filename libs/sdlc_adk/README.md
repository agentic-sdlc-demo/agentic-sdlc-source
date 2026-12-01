# sdlc_adk

What the platform's ADK agents share ([Agent Runtime](../../spec/components/agent-runtime.md),
[Workflow Engine](../../spec/components/workflow-engine.md)): the runtime's Google ID token for an MCP server, Gemini
with retries, the skills of `skills/`, a direct MCP `tools/call` for deterministic workflow steps, and an A2A client
for runs requested from the event gateway ([DEC-0018](../../spec/decisions/DEC-0018.md)). Nothing here decides
access: the headers a caller sends are its own, and the server decides.

```mermaid
flowchart LR
  AG[Agent / workflow step] --> MC[McpCaller<br/>tools/call with run headers]
  AG --> GM["gemini(name, location)<br/>retries 408/429/5xx"]
  AG --> SK["load_skills(skills_dir(...))"]
  AG --> A2[A2AClient<br/>send, get, task_summary]
  MC & A2 --> IT[IdTokens<br/>metadata server, refreshed]
  MC --> MCP[MCP server]
  A2 --> GW[event_gateway /a2a]
```

| Name | What it does |
|---|---|
| `IdTokens`, `fetch_id_token(audience)` | The runtime's ID token for an audience, cached and refreshed before expiry |
| `gemini(name, location, project)` | A Vertex AI Gemini model with retries on transient errors |
| `skills_dir(candidates)`, `load_skills(folder)` | The first existing skills folder; every `SKILL.md` by name |
| `McpCaller`, `StepError` | A direct MCP call from a deterministic step; tool errors as `StepError(code, message)` |
| `A2AClient(url, headers)`, `task_summary(task)` | Send a request to the event gateway and read its task |

## Build and test

```sh
cd libs/sdlc_adk && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: user_agent, ci_workflow_agent, a2a_router.
