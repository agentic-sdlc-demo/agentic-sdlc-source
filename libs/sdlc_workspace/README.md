# sdlc_workspace

Starting the Code Workspace job and reading its result, for event_agent_mcp
([Code Workspace](../../spec/components/code-workspace.md); [DEC-0015](../../spec/decisions/DEC-0015.md),
[DEC-0018](../../spec/decisions/DEC-0018.md)).

```mermaid
sequenceDiagram
  participant E as execute()
  participant S as artifacts/system/runs/RUN/workspace-N/
  participant R as JobRunner
  participant CR as Cloud Run Admin API
  E->>S: request.json (+ files)
  E->>R: run(request)
  R->>CR: POST jobs/JOB:run (REQUEST_PATH override)
  loop until completionTime
    R->>CR: GET executions/EXECUTION
  end
  E->>S: read result.json
```

- `execute(runner, store_root, prefix, run_id, request, files)` writes the request, runs it and returns
  `result.json`; inputs are removed once the job has run.
- `JobRunner(job, timeout_seconds)`: starts an execution with overrides and follows **the execution** (not the start
  operation, which would need a project-wide read). It needs `roles/run.jobsExecutorWithOverrides` and
  `roles/run.viewer` on that job only.
- `LocalRunner`: the Code Workspace's own code in process (local environment only).
- Errors are `WorkspaceFailed(code, message)`, naming the step that failed.

## Build and test

```sh
cd libs/sdlc_workspace && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: event_agent_mcp.
