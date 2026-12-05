# code_workspace

The Cloud Run job where ci_workflow_agent's changes are applied, built, tested and pushed
([component](../spec/components/code-workspace.md), [DEC-0015](../spec/decisions/DEC-0015.md),
[DEC-0018](../spec/decisions/DEC-0018.md)). Started only by event_agent_mcp (`workspace_run`), one execution per
request; it keeps nothing between executions.

## Architecture

```mermaid
sequenceDiagram
  participant EM as event_agent_mcp
  participant ST as Artifact bucket<br/>artifacts/system/runs/
  participant J as code_workspace execution
  participant R as Target repository
  EM->>ST: request.json (+ files)
  EM->>J: jobs:run, REQUEST_PATH override
  J->>ST: read request.json
  J->>R: fetch agentic-sdlc/feature/ID (or the default branch)
  J->>J: apply change set, commit
  J->>J: setup, build, test (repository's declared commands)
  J->>R: push agentic-sdlc/feature/ID
  J->>ST: result.json (ok, pushed, commit, steps)
  EM->>J: follow the execution to its end
  EM->>ST: read result.json
```

One execution reads `<STORE_MOUNT_PATH>/<REQUEST_PATH>/request.json`, then:

1. fetches `agentic-sdlc/feature/<control-id>` if it was pushed before, else the default branch;
2. applies the change set (whole files or deletions, inside the repository, never `.git`); a change set that writes
   one of the repository's declared lockfiles is refused;
3. when the change set touches a manifest named in `workspace.lock.when`, runs the lock commands
   (`workspace.lock.run`, [DEC-0027](../spec/decisions/DEC-0027.md)): their changes to the declared lockfiles
   (`files`) are kept, every other change they make is undone, and a failing lock command ends the execution with
   nothing committed or pushed;
4. commits the change set with its lockfiles;
5. runs the repository's declared `setup`, `build` and `test` commands (`workspace` on the repository in the
   team's configuration) in order, stopping at the first failure;
6. pushes the commit to that `agentic-sdlc/feature/` branch (no other branch is ever pushed);
7. writes `result.json` next to the request: `ok`, `pushed`, `commit`, `lock_files`, and each step's exit code,
   duration and log tail.

The machine user's token reaches git only as an HTTP header through git's environment; the repository's own
commands run with `PATH`, `HOME` and the locale only. A failing build or test is a result for the agent, not a failed
execution. The image has git, Python 3.12 and Node.js.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `STORE_MOUNT_PATH` | required | Mount of the artifact bucket |
| `REQUEST_PATH` | set per execution | `artifacts/system/runs/<run>/workspace-<n>` |
| `WORKSPACE_MODE` | `system` | The only mode, set on the job |
| `SYSTEM_TOKEN_<PROVIDER>` | - | The machine user's token, for example `SYSTEM_TOKEN_GITHUB` (Secret Manager) |
| `WORKSPACE_TIMEOUT_SECONDS` | `1100` | All commands of one execution |
| `WORKSPACE_GIT_NAME`, `WORKSPACE_GIT_EMAIL` | `ci_workflow_agent` | The commits' author |
| `LOG_LEVEL` | `INFO` | Minimum log level |

How a repository is built: `systems.repositories[].workspace` in `config/env/<env>/teams/<team>.yaml`.

## Build and test

```sh
cd code_workspace && uv run pytest        # needs git
docker build -f code_workspace/Dockerfile -t code-workspace .   # from the repository root
```

## Run locally

event_agent_mcp with `WORKSPACE_MODE=local` runs the same code in process (local environment only). By hand:

```sh
STORE_MOUNT_PATH=.data/store REQUEST_PATH=artifacts/system/runs/r1/workspace-1 SYSTEM_TOKEN_GITHUB=<token> \
  uv run sdlc-code-workspace
```

## Deploy to Google Cloud

Terraform: [infra/gcp/events.tf](../infra/gcp/events.tf) (`google_cloud_run_v2_job.code_workspace`). Runs as
`sdlc-dev-code-workspace`, Gen2, through the platform network and Cloud NAT (package registries); mounts
`artifacts/system/runs/`; reads `system-pat-github`. Only event_agent_mcp may start it (with overrides) and read its
executions.

```sh
TAG=$(git rev-parse --short=12 HEAD); REPO=europe-west3-docker.pkg.dev/<project>/sdlc-dev
docker build -f code_workspace/Dockerfile -t $REPO/code-workspace:$TAG . && docker push $REPO/code-workspace:$TAG
# infra/gcp/dev.tfvars: code_workspace_image = "$REPO/code-workspace:$TAG"
terraform -chdir=infra/gcp plan -var-file=dev.tfvars -out=dev.tfplan && terraform -chdir=infra/gcp apply dev.tfplan
```

## Operations

```sh
gcloud run jobs executions list --job sdlc-dev-code-workspace --region europe-west3 --limit 10
gcloud storage cat gs://<artifact bucket>/artifacts/system/runs/<run>/workspace-<n>/result.json
```
