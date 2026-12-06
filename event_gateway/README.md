# event_gateway

Receives, verifies, deduplicates and triages events, and starts unattended runs
([component](../spec/components/event-gateway.md), [DEC-0015](../spec/decisions/DEC-0015.md),
[DEC-0018](../spec/decisions/DEC-0018.md), [DEC-0019](../spec/decisions/DEC-0019.md)). One image, two
deployments: the Cloud Run **service** (webhooks, simulations, A2A requests) and the Cloud Run **job**
`sdlc-dev-event-runner`, which follows one run to its end.

## Architecture

```mermaid
flowchart LR
  GH[GitHub webhook] -- "POST /webhooks/github<br/>HMAC signature" --> S
  CM[Cloud Monitoring] -- "POST /webhooks/google_cloud<br/>basic auth" --> S
  UI[sdlc_ui] -- "POST /simulate<br/>ID token + user" --> S
  UA[user_agent] -- "POST /a2a (A2A 1.0)<br/>ID token + user" --> S
  subgraph Service["event_gateway service"]
    S[Verify] --> TR[Triage against<br/>subscriptions.yaml]
    TR --> Q[Claim run, throttle,<br/>write job]
  end
  Q -- "jobs:run<br/>RUN_JOB=jobs/RUN.json" --> J
  subgraph Job["event-runner job (same image)"]
    J[run-job] --> RS[Create session once,<br/>stream to the end]
    RS --> FO[Record result,<br/>follow-on reviews]
  end
  RS -- "Agent Runtime API" --> CI[ci_workflow_agent engine]
  RS -- "Agent Runtime API" --> OPS[operations_agent engine]
  FO -- "jobs:run" --> J
  Q & RS & FO -.-> EV[(Artifact bucket events/<br/>deliveries, claims, jobs,<br/>runs, active, a2a)]
  CFG[(Active bundle)] -.-> TR
```

- **Webhooks** (`POST /webhooks/github`, public): `X-Hub-Signature-256` is checked with `WEBHOOK_SECRET_GITHUB`
  before anything else. A verified delivery is matched against `subscriptions.yaml`, for the teams in `system.yaml`
  only; a match claims the delivery under `events/deliveries/` (a redelivery starts nothing) and queues its runs;
  the answer is `202` at once.
- **Google Cloud events** (`POST /webhooks/google_cloud`, public, [DEC-0030](../spec/decisions/DEC-0030.md)): a
  Cloud Monitoring webhook channel with basic authentication, whose password is `WEBHOOK_SECRET_GOOGLE_CLOUD`. The
  policy's user labels say what the incident stands for: `sdlc_event` (`alert`, `deployment`, `job_execution`) and,
  for an opened deployment or job incident, `sdlc_action` (`ready`, `failed`); a closed incident is `closed`. The
  team is the system identity's team whose `systems.google_cloud` declares the service or job in that project and
  region. The run gets the project, service or job, revision or execution and incident as inputs, never the
  incident's summary. An undeclared or unknown incident is acknowledged (`202`) and ignored, so it is not retried.
- **Runs are named by facts**: a pull request's repository, number and commit (the merge commit once merged), the
  subscription, and what a request added (`repo`, `feedback`, `revision`). Each run is claimed once under
  `events/claims/`, so a webhook, a simulation and a request for the same facts start one run. `ci_implement` runs
  once per `features/<id>/plan-<repo>.md` in the merged feature.
- **Simulated events** (`GET|POST /simulate`, sdlc_ui only, [DEC-0016](../spec/decisions/DEC-0016.md)): sdlc_ui
  proves itself with its ID token and forwards the user, who must be in a team in `simulation.teams`. `POST` takes
  `{team, subscription, repository, number}`; the gateway reads the pull request from the provider and the event
  takes the webhook's path, marked `simulated`.
- **A2A requests** (`/a2a`, JSON-RPC; card at `/a2a/.well-known/agent-card.json`): a declared requester (a surface
  in some subscription's `requesters`, today user_agent) asks for a user; `X-SDLC-Origin-Surface` is audited. Data
  part: `{skill: implement | review | confirm, repository, number, repo?, feedback?, revision?}`. `implement` needs
  the feature's pull request merged by a person; `review` an open one; `confirm` an incident or bug record's pull
  request (`agentic-sdlc/<kind>/<fingerprint>`) merged into main on the control repository by a person. The answer is a task under
  `events/a2a/<user>/`, for its requester only, whose state follows the runs' records.
- **The event runner** (no Cloud Tasks): each run is written to `events/jobs/<run>.json` and handed to an execution
  of `RUNNER_JOB` with `RUN_JOB` as its only override. The execution creates the run's session on the event agents'
  engine once (kept under `events/runs/`, so a retry continues it), waits until the run's `not_before` (a
  subscription's `delay_minutes`), streams the run on the engine of the run's agent within the subscription's
  minutes, keeps the trimmed final output as the run's result, and exits non-zero on failure so the job retries.
  After an implementation that opened or revised a pull request, it queues the security and quality reviews of the
  new commit.
- **Throttle**: at most `MAX_RUNS_PER_TEAM` runs of a team in progress (`events/active/<team>/`); beyond that a
  webhook gets 429 and a request is rejected `busy`. A run that could not start is not claimed.

Every delivery received, matched, ignored, duplicated or rejected, and every run started and finished, is audited
with its metadata; payloads and secrets never are.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8084` | Port (Cloud Run sets it) |
| `SDLC_ENV` | `local` | Environment |
| `CONFIG_SOURCE` | required | Configuration bucket (`gs://...`) or folder |
| `PUBLIC_URL` | required | This service's URL: audience of callers' ID tokens |
| `AGENT_URLS` | `AGENT_URLS` or `AGENT_URL` | Each event agent's engine: `ci_workflow_agent=<URL>,operations_agent=<URL>`, a URL being `https://<region>-aiplatform.googleapis.com/v1/projects/<p>/locations/<r>/reasoningEngines/<id>`; a run of an agent without one is skipped |
| `AGENT_URL` | - | ci_workflow_agent's engine, when `AGENT_URLS` does not name it (the one engine before DEC-0030) |
| `AGENT_AUTH` | `google` | `google`, or `none` locally |
| `EVENTS_BUCKET` | required | Bucket for `events/`; `EVENTS_DIR`, a folder, locally only |
| `TASKS_MODE` | `job` | `job` (an execution of `RUNNER_JOB` per run) or `inline` (in process, locally only) |
| `RUNNER_JOB` | required in `job` mode | `projects/<p>/locations/<r>/jobs/<prefix>-event-runner` |
| `MAX_RUNS_PER_TEAM` | `5` | Runs of one team in progress at once |
| `RUN_JOB` | - | Set per execution of the event runner: `jobs/<run>.json` |
| `WEBHOOK_SECRET_<PROVIDER>` | - | `WEBHOOK_SECRET_GITHUB`; `WEBHOOK_SECRET_GOOGLE_CLOUD`, the Monitoring channel's basic-auth password (Secret Manager); without one, that provider's webhooks are refused |
| `SYSTEM_TOKEN_<PROVIDER>` | - | `SYSTEM_TOKEN_GITHUB`: reads pull requests for simulations and requests (Secret Manager) |
| `CONFIG_REFRESH_SECONDS` | `30` | How often the active bundle is re-checked |
| `LOG_LEVEL` | `INFO` | Minimum log level |

Commands: `sdlc-event-gateway` serves; `sdlc-event-gateway run-job` is the event runner (reads `RUN_JOB`).

## Build and test

```sh
cd event_gateway && uv run pytest
docker build -f event_gateway/Dockerfile -t event-gateway .   # from the repository root
```

## Run locally

The tests cover the whole path with a faked Agent Runtime and Cloud Run API. ci_workflow_agent has no local runtime,
so a gateway started by hand verifies, triages and claims, but its runs need a real engine in `AGENT_URL`:

```sh
SDLC_ENV=local CONFIG_SOURCE=.data/config PUBLIC_URL=http://localhost:8084 EVENTS_DIR=.data/events \
TASKS_MODE=inline AGENT_URL=<an event agents engine URL> uv run sdlc-event-gateway
```

## Deploy to Google Cloud

Terraform: [infra/gcp/events.tf](../infra/gcp/events.tf). The service and the job run as `sdlc-dev-event-gateway`,
which may start the job with overrides (on that job only), read `events/` and the configuration, and use the event
agents' engine. The service is public: webhooks carry no Google identity, and every other endpoint needs a declared
caller's ID token.

```sh
TAG=$(git rev-parse --short=12 HEAD); REPO=europe-west3-docker.pkg.dev/<project>/sdlc-dev
docker build -f event_gateway/Dockerfile -t $REPO/event-gateway:$TAG . && docker push $REPO/event-gateway:$TAG
# infra/gcp/dev.tfvars: event_gateway_image = "$REPO/event-gateway:$TAG" (and event_agent_engine)
terraform -chdir=infra/gcp plan -var-file=dev.tfvars -out=dev.tfplan && terraform -chdir=infra/gcp apply dev.tfplan
```

The webhook URL is `terraform output -raw event_gateway_webhook_url`; set the same secret as `webhook-github`.

## Operations

```sh
gcloud run jobs executions list --job sdlc-dev-event-runner --region europe-west3 --limit 10
gcloud storage ls gs://<artifact bucket>/events/active/ --recursive      # runs in progress
gcloud storage cat gs://<artifact bucket>/events/runs/<run>.json         # a run's record and result
gcloud logging read 'resource.labels.service_name="event-gateway" AND jsonPayload.log_type="sdlc_audit"'
```

A run's record keeps `status` and the workflow's `result` (for example `blocked` with a reason, or the pull request
and review counts); user_agent's `run_status` reads the same through the A2A task.
