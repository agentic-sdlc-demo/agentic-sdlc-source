# event_gateway

Receives, verifies, deduplicates and triages events, and starts unattended runs
([component](../spec/components/event-gateway.md), [DEC-0015](../spec/decisions/DEC-0015.md)). Cloud Run service.

- `POST /webhooks/github` (public): the `X-Hub-Signature-256` HMAC is checked with `WEBHOOK_SECRET_GITHUB` before
  anything else. A verified delivery is matched against `subscriptions.yaml` of the active configuration, for the
  teams in `system.yaml` only. A match claims the delivery under `events/deliveries/` (create-if-absent: a
  redelivery starts nothing) and queues its runs; the answer is `202` at once.
- **Runs are named by facts** ([DEC-0018](../spec/decisions/DEC-0018.md)): a pull request's repository, number and
  commit (the merge commit once merged, else the head), the subscription, and what a request added. Each run is
  claimed once under `events/claims/`, so a webhook, a simulation and a request for the same facts start one run. A
  subscription with a `repo` input (`ci_implement`) runs once per `features/<id>/plan-<repo>.md` in the merged
  feature, read from the control repository with `SYSTEM_TOKEN_<PROVIDER>`.
- `GET /simulate`, `POST /simulate` (sdlc_ui only; [DEC-0016](../spec/decisions/DEC-0016.md)): simulated events
  until the webhooks are set up. sdlc_ui proves itself with its ID token for `PUBLIC_URL` and forwards the user, who
  must be a member of a team in `simulation.teams` of `system.yaml`. `GET` lists the subscriptions they may send;
  `POST` takes `{team, subscription, repository, number}` for a pull request event and reads its branches and merge
  from the provider with `SYSTEM_TOKEN_<PROVIDER>`. The event, with a delivery ID `sim-<hash of its facts>`, then
  takes the webhook's path, marked `simulated` with the user's ID.
- **The event runner** ([DEC-0019](../spec/decisions/DEC-0019.md); Cloud Tasks are not used): each run is written to
  `events/jobs/<run>.json` and handed to an execution of the Cloud Run job `RUNNER_JOB` (this image, command
  `sdlc-event-gateway run-job`, with `RUN_JOB=jobs/<run>.json` as its only override). The execution creates the
  run's session on the event agents' Agent Runtime once (kept under `events/runs/`, so a retried execution continues
  it) with the team, subscription, run ID, event and inputs in its state, and follows the run to its end within the
  subscription's minutes; a failed run exits non-zero and the job retries it. At most `MAX_RUNS_PER_TEAM` runs of a
  team are in progress (`events/active/<team>/`); beyond that a webhook gets 429 and a request is rejected `busy`. A
  run that could not be started is not claimed, so the next delivery or request starts it. The workflow's final output is kept, trimmed, as the run's result. When an implementation
  opened or revised a pull request, the security and quality reviews of its new commit are queued.
- `/a2a` (A2A 1.0 JSON-RPC; card at `/a2a/.well-known/agent-card.json`): runs a declared requester (a surface in
  some subscription's `requesters`, today user_agent) asks for one of its users, proved by its ID token for
  `PUBLIC_URL` and forwarding the user; `X-SDLC-Origin-Surface` is audited and must be a declared user surface. The
  data part is `{skill: implement | review, repository, number, repo?, feedback?}`. The user must be in a team the
  system identity acts for whose repository it is; the pull request's facts come from GitHub (`implement`: merged
  by a person; `review`: open). The answer is a task, kept under `events/a2a/<user>/` for its requester only, whose
  state follows the runs' records (working, then completed or failed) with one data artifact per finished run.

Every delivery received, matched, ignored, duplicated or rejected, and every run started and finished, is audited
with its metadata; payloads and secrets never are.

Build and test from this folder: `uv run pytest`.

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8084` | Port to listen on (Cloud Run sets it) |
| `SDLC_ENV` | `local` | Environment name |
| `CONFIG_SOURCE` | - | Configuration bucket (`gs://...`) or folder; required |
| `PUBLIC_URL` | - | This service's URL: the audience of callers' ID tokens (`/simulate`, `/a2a`); required |
| `WEBHOOK_SECRET_<PROVIDER>` | - | A provider's webhook secret, for example `WEBHOOK_SECRET_GITHUB` (Secret Manager) |
| `SYSTEM_TOKEN_<PROVIDER>` | - | The machine user's token, for example `SYSTEM_TOKEN_GITHUB`: reads pull requests for simulated events (Secret Manager) |
| `EVENTS_BUCKET` | - | Bucket for `events/` (deliveries and runs); `EVENTS_DIR`, a folder, in the local environment only |
| `TASKS_MODE` | `job` | `job` (an execution of `RUNNER_JOB` per run) or `inline` (in process, local environment only) |
| `RUNNER_JOB` | - | `projects/<p>/locations/<r>/jobs/<prefix>-event-runner` |
| `MAX_RUNS_PER_TEAM` | `5` | Runs of one team in progress at once |
| `RUN_JOB` | - | Set per execution of the event runner: `jobs/<run>.json` |
| `AGENT_URL` | - | The event agents' engine: `https://<region>-aiplatform.googleapis.com/v1/projects/<p>/locations/<r>/reasoningEngines/<id>` |
| `AGENT_AUTH` | `google` | `google`, or `none` in the local environment only |
| `CONFIG_REFRESH_SECONDS` | `30` | How often the active bundle is re-checked |
| `LOG_LEVEL` | `INFO` | Minimum log level |
