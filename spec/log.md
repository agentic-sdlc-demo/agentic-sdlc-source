## 2026-12-07

* **Added**: [DEC-0031](decisions/DEC-0031.md), proposed: phase 7 evaluates the agents in two layers (recorded cases
  with the real model on every pull request that can change their behaviour, through a CI identity with model access
  only; live tasks nightly in development), turns incidents into cases, and hardens tracing, response time, Agent
  Runtime probes, alert drills, image builds, drift and the leaked-PAT runbook; the pass rates are the user's to set.
* **Changed**: phase 6 milestone 8 ([DEC-0030](decisions/DEC-0030.md)): [event_agent_mcp](components/event-agent-mcp.md)
  gains `ops_traces` in `ops_read`, a declared service's requests from Cloud Trace (Cloud Run's request spans only,
  no query strings), with `roles/cloudtrace.user` ([GCP Foundation](components/gcp-foundation.md));
  [operations_agent](components/operations-agent.md)'s analysts may call it twice, and the alert triage and
  deployment check skills say when.
* **Changed**: [GCP Foundation](components/gcp-foundation.md): the engines' service accounts (interactive agents,
  event agents) also hold `roles/aiplatform.sessionUser`, in development and in the standalone Terraform, after
  Agent Runtime refused them their own session store (403 on `aiplatform.sessions.*`) although `roles/aiplatform.user`
  includes those permissions; sdlc_ui's chat list answered 502 until then.

## 2026-12-06

* **Changed**: [Build Packaging](components/build-packaging.md): the standalone Terraform (`infra/standalone/`)
  catches up with phase 6 ([DEC-0030](decisions/DEC-0030.md)): operations_agent's engine from its package (named in
  the event gateway's `AGENT_URLS`), event_agent_mcp's read roles and its `artifacts/teams/` access and mount, the
  `webhook-google-cloud` secret, and behind `ops_alerts_enabled` Cloud Monitoring's webhook channel and five alert
  policies with the gateway's `WEBHOOK_SECRET_GOOGLE_CLOUD`.
* **Changed**: [event_agent_mcp](components/event-agent-mcp.md): when no tag points at a revision's image digest, its
  commit is the tag of the newest image index (of the package's last 20 versions) that holds it, since Docker's
  default build tags the index and Cloud Run runs the image in it.
* **Changed**: [Event Gateway](components/event-gateway.md): the event runner lets a new session settle (5 s) and
  tries a refused session creation, or a stream that fails or ends without the workflow's result, up to three more
  times within the run (after 10, 30 and 60 s) on the same session, since Agent Runtime intermittently refuses an
  engine its own session store in development. Only then is the execution failed for the job to retry.
* **Changed**: phase 6 milestone 7 ([DEC-0030](decisions/DEC-0030.md)): Cloud Run reports every revision's image by
  digest, so [event_agent_mcp](components/event-agent-mcp.md) finds a revision's commit among the image's tags in
  Artifact Registry, and the [GCP Foundation](components/gcp-foundation.md) gives it `roles/artifactregistry.reader`
  beside the other operations read roles. Without it no deployment outcome could reach its commit.
* **Changed**: [Event Gateway](components/event-gateway.md): a run whose engine stream ends without the workflow's
  result (Agent Runtime intermittently refusing an engine its own session store, seen in development) is recorded as
  `failed` (`no_result`) and fails the event runner's execution, so the job retries it and the resumable workflow
  continues the same session; before, it was recorded as `done` with no result. Only an output with a `status` is
  the workflow's result; a step's output (the route's inputs) is not.
* **Changed**: [Event Gateway](components/event-gateway.md): Cloud Monitoring's notification of a log-based alert on a
  Cloud Run revision carries its `configuration_name` but no `service_name`, so the service is taken from it (on Cloud
  Run they are the same); before, every revision-ready notification was ignored. An ignored notification is audited
  with the check that failed and the names of its labels.
* **Changed**: phase 6 milestone 6 ([DEC-0030](decisions/DEC-0030.md)), development:
  [GCP Foundation](components/gcp-foundation.md) gives event_agent_mcp the log, metric and Cloud Run read roles and
  the `artifacts/teams/` mount, the event gateway `AGENT_URLS` with operations_agent's engine, and a Cloud Monitoring
  webhook channel with five alert policies ([Observability](components/observability.md)); the
  [Configuration Registry](components/configuration-registry.md) turns operations_agent's six subscriptions on, and
  every environment's system identity gets `ops_read` and `ops_write` (development's also the team `sdlc-platform`).
* **Changed**: phase 6 milestone 5 ([DEC-0030](decisions/DEC-0030.md)): [operations_agent](components/operations-agent.md)
  is built, on its own engine, with six workflows (`alert_triage`, `alert_closed`, `deployment_check`,
  `deployment_failed`, `job_failure`, `incident_confirm`) and the [Skill Library](components/skill-library.md)'s five
  operations skills. The event agents' runtime application and headers move to `libs/sdlc_adk`
  (`sdlc_adk.event_runs`), shared with [ci_workflow_agent](components/ci-workflow-agent.md). The
  [Configuration Registry](components/configuration-registry.md)'s alert, deployment and job subscriptions may also
  call `incident_jira`, to comment a new occurrence on a confirmed record's issue.
* **Changed**: phase 6 milestone 4 ([DEC-0030](decisions/DEC-0030.md)): [event_agent_mcp](components/event-agent-mcp.md)
  serves `ops_read` (logs, metrics, revisions and executions of the team's declared Cloud Run services and jobs) and
  `ops_write` (`incident_record` as a team artifact per fingerprint, `incident_jira` only for a record merged on the
  control repository, `commit_comment` on a deployed commit and its pull request);
  [user_agent_mcp](components/user-agent-mcp.md) `record_publish` and `record_status`; [user_agent](components/user-agent.md)
  `confirm_record` and `request_record_issue`; [sdlc_ui](components/sdlc-ui.md)'s record confirmation card; the
  [Control Repository](components/control-repository.md)'s `incidents/` and `bugs/` records; the
  [Connectors](components/connectors.md)' Jira label search and comment, and GitHub commit comments. The event agents'
  surface lists `ops_read` and `ops_write`.
* **Changed**: [Event Gateway](components/event-gateway.md), phase 6 milestone 3
  ([DEC-0030](decisions/DEC-0030.md)): `/webhooks/google_cloud` with basic authentication turns Cloud Monitoring
  incidents into `google_cloud` events for the team declaring the service or job; runs named by the incident, the
  revision or the execution; `delay_minutes` waited out by the event runner (with the run's minutes at most 25, checked
  by the [Configuration Registry](components/configuration-registry.md)); `AGENT_URLS`, one engine per agent; `confirm`
  on `/a2a` for a record merged on the control repository.
* **Changed**: phase 6 milestone 2 ([DEC-0030](decisions/DEC-0030.md)), team artifacts: the
  [Artifact Store](components/artifact-store.md) keeps them under `artifacts/teams/<team>/` for 30 days (the
  library `libs/sdlc_artifacts`); [user_agent_mcp](components/user-agent-mcp.md) lists them for the team's members
  and reads them with `team`, audited, never deleted; [sdlc_ui](components/sdlc-ui.md) shows a team badge and a filter.
  DEC-0030 and [FR-ART-002](requirements/functional/FR-ART-002.md) name the prefix `artifacts/teams/<team>/`.
* **Changed**: [Configuration Registry](components/configuration-registry.md), phase 6 milestone 1
  ([DEC-0030](decisions/DEC-0030.md)): `systems.google_cloud` and Jira `issue_types` on teams, `google_cloud` events
  and `delay_minutes` in subscriptions, the `ops_read` and `ops_write` tool groups, and operations_agent's six
  subscriptions, declared and off.
* **Accepted**: [DEC-0030](decisions/DEC-0030.md), decided by the user, phase 6: Google Cloud alerts (metric and log-based) as Cloud
  Monitoring webhooks to the event gateway, no Pub/Sub; the team from a new `systems.google_cloud`;
  [operations_agent](components/operations-agent.md) on its own engine with six workflows; `ops_read` tools on
  [event_agent_mcp](components/event-agent-mcp.md); incident records as team artifacts that the team's members see in
  their artifact list; incidents and bugs become Jira issues only after any team member confirms one in chat and a
  person merges it on the team's control repository (DEC-0012); `incident_confirm` then starts from the merge's webhook
  or an A2A request from chat; traces after the
  exit gate. [FR-ART-002](requirements/functional/FR-ART-002.md) (team artifacts),
  [FR-TRIG-005](requirements/functional/FR-TRIG-005.md), [FR-SDLC-008](requirements/functional/FR-SDLC-008.md),
  [FR-SDLC-010](requirements/functional/FR-SDLC-010.md) and [FR-SDLC-012](requirements/functional/FR-SDLC-012.md)
  say so; components follow in the milestones.
* **Accepted**: [DEC-0029](decisions/DEC-0029.md), decided by the user: who may merge is the provider's branch rules'
  to enforce, and declaring a machine user (`machine_users`, `control_repo.system_accounts`) is optional; with none
  declared, every merge approves. [FR-CONN-004](requirements/functional/FR-CONN-004.md)'s criterion,
  [DEC-0018](decisions/DEC-0018.md)'s exit gate, the [Control Repository](components/control-repository.md) and the
  [Configuration Registry](components/configuration-registry.md) say so. Development's GitHub system connection stays
  the user's token, with no machine user declared.

## 2026-12-05

* **Accepted**: [DEC-0028](decisions/DEC-0028.md), by the user: every build package carries the standalone
  Terraform bundle (`terraform/`), and the agents deploy to Agent Runtime from their packages' `agent_runtime/`. It
  answers [DEC-0025](decisions/DEC-0025.md)'s open question on deploying agents from a package;
  [Build Packaging](components/build-packaging.md) no longer calls it proposed.
* [DEC-0027](decisions/DEC-0027.md) built: `workspace.lock` (`when`, `run`, `files`) in the teams schema, with the
  compiler refusing a lockfile glob that matches a manifest; the [Code Workspace](components/code-workspace.md)'s lock
  step before the commit; [event_agent_mcp](components/event-agent-mcp.md) passing it through, refusing a change set
  that writes a lockfile and reporting `lock_files`; the lockfiles in the implementer's brief and in DEC-0024's pushed
  paths ([ci_workflow_agent](components/ci-workflow-agent.md)); the `implementation` skill
  ([Skill Library](components/skill-library.md)). Development's taskslist repository declares it for npm.
  [FR-SDLC-006](requirements/functional/FR-SDLC-006.md)'s note and the
  [Configuration Registry](components/configuration-registry.md) say so.
* **Accepted**: [DEC-0027](decisions/DEC-0027.md), by the user: lockfiles regenerated by a declared lock step
  (`workspace.lock`) in the Code Workspace, before the commit. Not built yet.
  [FR-SDLC-006](requirements/functional/FR-SDLC-006.md) gains the criterion and notes that, until it is built, a run
  that changes dependencies stops for a person.
* **Proposed**: [DEC-0028](decisions/DEC-0028.md), a standalone Terraform bundle in every build package
  (`infra/standalone/`, copied as `terraform/`: `shared.tf` and one file per component, each applied by its own
  pipeline once its image or package is set), and the agents deployed to Agent Runtime from their packages
  (`agent_runtime/source.tar.gz`, deterministic, and `engine.json`). Built ahead of acceptance, to test in a new
  project. [Build Packaging](components/build-packaging.md) updated.
* [DEC-0028](decisions/DEC-0028.md)'s Terraform: `name_prefix` for resource names (default `sdlc-<env>`), checked
  against the 30-character limit of service account ids; the example environment is `stg`.
* [Build Packaging](components/build-packaging.md): staging a package again keeps `terraform/`'s local files
  (variables, state, plans, `backend.tf`, `.terraform/`) and replaces only the bundle's files.
* `infra/standalone/build_images.sh`: builds and pushes the Cloud Run components' images from a package's folders,
  tagged with its commit, and prints their Terraform variables; the README's image step uses it.
* `infra/standalone/README.md`: deploying a new project step by step from a staged package, with state in a bucket
  under the environment's name.
* **Proposed**: [DEC-0027](decisions/DEC-0027.md), lockfiles regenerated by a declared lock step in the
  [Code Workspace](components/code-workspace.md), before the commit: `workspace.lock` (`when`, `run`, `files`) on a
  repository; the implementer never writes a lockfile. Not built. [FR-SDLC-006](requirements/functional/FR-SDLC-006.md)
  changes on acceptance.
* [ci_workflow_agent](components/ci-workflow-agent.md): the review brief carries the pull request's description,
  as data, read by [event_agent_mcp](components/event-agent-mcp.md)'s `pull_request_checks`. The quality review
  reported every agent pull request as carrying no Jira key, because it saw only the title; the platform puts the
  keys in the description, which the traceability rule (title or description) allows.

* **Accepted**: [DEC-0024](decisions/DEC-0024.md), by the user: a revision reads its pull request's CI checks into
  its brief, and its result counts a finding as addressed only when its own pushes back it.
  [FR-SDLC-006](requirements/functional/FR-SDLC-006.md) gains that criterion;
  [ci_workflow_agent](components/ci-workflow-agent.md) no longer calls it proposed. Still open, as separate
  decisions: a revision cannot regenerate a lockfile, and the title rule conflicts with the quality review's
  traceability check.
* **Accepted**: [DEC-0025](decisions/DEC-0025.md), by the user: one self-contained build folder per component,
  made by `tools/stage_build.py`, which may also carry an environment's configuration (`--config-env`). Its open
  questions (base images, Agent Runtime deployment from a package, checksums) stay open.
  [Build Packaging](components/build-packaging.md), [ci_workflow_agent](components/ci-workflow-agent.md),
  [operations_agent](components/operations-agent.md), [NFR-OPS-004](requirements/non-functional/NFR-OPS-004.md) and
  [NFR-ARCH-003](requirements/non-functional/NFR-ARCH-003.md) no longer call it proposed.
* **Accepted**: [DEC-0026](decisions/DEC-0026.md), by the user, after the ingest job published a new store on
  development and Knowledge Search loaded it without a restart. [FR-KNOW-001](requirements/functional/FR-KNOW-001.md)
  gains the criterion: keeping the store in step means running the ingest job; no image is rebuilt.
  [DEC-0011](decisions/DEC-0011.md) notes the part DEC-0026 supersedes (the store built into the image).
  [Ingest Pipeline](components/ingest-pipeline.md), [Knowledge Search](components/knowledge-search.md) and
  [Knowledge Store](components/knowledge-store.md) no longer call it proposed.

## 2026-12-04

* **Proposed**: [DEC-0026](decisions/DEC-0026.md), knowledge refreshed by an ingest job into the knowledge bucket and
  read by Knowledge Search without a rebuild; built ahead of acceptance. The job (`<prefix>-knowledge-ingest`, by
  hand or nightly through Cloud Scheduler) publishes `stores/<id>/` and then `current.json`, only when every source
  succeeded; Knowledge Search loads the current store at start-up and checks every `KNOWLEDGE_REFRESH_SECONDS`.
  [Ingest Pipeline](components/ingest-pipeline.md), [Knowledge Store](components/knowledge-store.md) and
  [Knowledge Search](components/knowledge-search.md) describe it; the Cloud Build refresh
  (`knowledge_ingest/cloudbuild.yaml`) is gone. [FR-KNOW-001](requirements/functional/FR-KNOW-001.md) changes on
  acceptance.
* [Build Packaging](components/build-packaging.md): `tools/stage_build.py --config-env <env>` (repeatable) stages
  each environment's configuration in its own folder, `config/<env>/`: the compiled bundle, already activated, in the
  configuration bucket's layout (`store/`), and the YAML it came from (`source/`). It now depends on the
  [Configuration Registry](components/configuration-registry.md). [DEC-0025](decisions/DEC-0025.md) (still
  proposed) mentions it.

## 2026-12-03

* [sdlc_ui](components/sdlc-ui.md): the browser no longer keeps the artifact attached to each chat; an artifact is
  attached only before a chat starts, so nothing reads it.

## 2026-12-02

* [sdlc_ui](components/sdlc-ui.md): an artifact is attached only to a new chat, before it starts; the artifact picker
  links each artifact to its comments on the Artifacts page.
* **Proposed**: [DEC-0025](decisions/DEC-0025.md), self-contained build packages for deploying in a regulated
  environment without direct access to the repository. New requirement
  [NFR-OPS-004](requirements/non-functional/NFR-OPS-004.md) and component
  [Build Packaging](components/build-packaging.md) (`tools/stage_build.py`), built ahead of acceptance. Each package
  is plain source laid out as it runs in `/app`: agents have `app/` with `agent_app.py`, other components have
  `main.py`. Third-party dependencies are pinned in `pyproject.toml`, and sdlc_ui is copied as it is.
  ci_workflow_agent and operations_agent gained Dockerfiles. NFR-ARCH-003 and both event-agent concepts note it.
  All components of a commit go into `agentic-sdlc-<commit>/`. The target environment has a private Python index
  and npm registry mirroring every public package, and runs the agents on Agent Runtime. Packages therefore install
  their dependencies and uv from `PYTHON_INDEX_URL`, and sdlc_ui's Dockerfile takes `NPM_CONFIG_REGISTRY`; both
  default to the public registries.

* **Proposed**: [DEC-0024](decisions/DEC-0024.md), a revision sees its pull request's CI and reports only what it
  pushed (FR-SDLC-006), after the revisions of `app-source#7` on 2026-12-01 worked around a failing check without
  seeing it and reported a title change no revision can make. Built in ci_workflow_agent and the `implementation`
  skill ahead of acceptance; ci-workflow-agent concept and FR-SDLC-006 note it.
* **Update**: development configuration `b8fc6d6cf05cbd34` active: `app-source` declares its `workspace` commands
  (`npm ci`, `npm run build`, `npm test`), so the Code Workspace builds and tests its changes before pushing.

* **Update**: sdlc_ui sends no telemetry to CopilotKit (NFR-SEC-005): `instrumentation.ts` turns CopilotKit's
  usage telemetry off when a server instance starts, in every environment, and the runtime tells the browser code.
  sdlc_ui concept updated (BFF).

* **Update**: sdlc_ui follow-ups to the workspace redesign (FR-SURF-001, FR-WFL-009, NFR-ARCH-003): starters offered only when
  the user's effective access in the scope has the tools their workflow starts from (`/api/me?team=`); a new chat
  named after what the user typed (`title` on `POST /api/chats`, the session's `sdlc_title`); Roboto from a pinned
  npm package through `next/font/local`, so builds fetch no fonts; "Working…" shown only while the chat's run is
  active, on its latest turn. sdlc_ui concept updated (Responsibilities).

## 2026-12-01

* **Update**: sdlc_ui workspace redesign (FR-SURF-001): a new shell with a searchable, starred chat list, starter
  prompts per team scope, a connections summary and a theme toggle; artifact comments and one attached artifact per
  chat, whose comments go to user_agent with the next message and are then cleared from the browser. sdlc_ui
  concept updated (Responsibilities, Owns). No BFF or API change.
* **Update**: [DEC-0020](decisions/DEC-0020.md) and [DEC-0023](decisions/DEC-0023.md) milestones 1-3 live on
  development: user-agent-mcp `d96d9e30e611` (revision 00020, after a first revision failed its startup probe
  while the Cloud Storage FUSE mounts took about 17 s), configuration `6d0f7e12f28d6ac1` with the payments
  context, and the user_agent engine with team context and skills on demand.
* **Update**: [DEC-0020](decisions/DEC-0020.md) and [DEC-0023](decisions/DEC-0023.md) milestone 3 built in
  user_agent: the team context kept in session state and refreshed (scope set, team changed, 5 minutes);
  instructions composed per model call (skill, extension, template, instructions, rules last); skills on
  demand through `TeamSkills` (global and team skills by name and description, loaded on demand, put away on a
  scope change); workflow steps keep their stage skill and load `knowledge-lookup` on demand; `set_team_scope`
  with confirmation. User Agent concept updated. ci_workflow_agent (DEC-0020 milestone 4) waits for the event
  agents' decision.
* **Update**: [DEC-0020](decisions/DEC-0020.md) and [DEC-0023](decisions/DEC-0023.md) milestone 2 built:
  user_agent_mcp's `team_context` (the call's team's instructions, extensions, templates and skill catalog;
  empty without a team) and `skill_get` (a team skill's files, only in its team's context), in the `identity`
  tool group. event_agent_mcp's comes with the event agents (decided later). User Agent MCP concept updated.
* **Update**: [DEC-0020](decisions/DEC-0020.md) milestone 1 and [DEC-0023](decisions/DEC-0023.md) milestone 1
  built: `sdlc-config` loads each team's context folder (instructions, extensions of global skills, team skills,
  templates), checks names, sizes, template headings (the design's `Knowledge tags` row included) and the tools a
  team skill lists, publishes it under the team's `context`, and `diff` lists what changed. The payments sample
  design template gains the `Knowledge tags` row. Configuration Registry concept and config README updated.
* **Update**: [DEC-0023](decisions/DEC-0023.md) accepted (chat skills `knowledge-lookup` and `brainstorm`; team
  skills not for the event agents yet): FR-SKILL-001, FR-SKILL-002, FR-TEAM-002, FR-CFG-004, FR-CFG-002 and
  FR-KNOW-002 changed; FR-SKILL-003 (skills load on demand) added. Built after DEC-0020's milestones 1 and 2.
* **Create**: [DEC-0023](decisions/DEC-0023.md), proposed: skills load on demand (agents start with each skill's
  name and description; a workflow step keeps its own stage skill inline); teams add skills of their own
  (`teams/<team>/skills/<team>-<name>/SKILL.md`), listed and loaded only in the team's context through a
  per-team `SkillToolset`, fetched with a new `skill_get`; payments sample `payments-pci-review`.
* **Update**: [DEC-0022](decisions/DEC-0022.md) milestones 1-8 live on development: configuration
  `b5017ccb480476cc` reaches sources by tags (`platform-code`, `tasklist`); knowledge-search
  `knowledge-search-00006-7gd` is knowledge_mcp over a tagged store; user-agent-mcp and sdlc-ui `011e0a4cf070`;
  the user_agent engine with the knowledge-lookup skill. Search was unavailable 11:27-11:36 UTC during the
  switch. Checked by the user in sdlc_ui. Milestone 9 (refusing the deprecated keys) remains.
* **Update**: [DEC-0022](decisions/DEC-0022.md) milestones 6 and 7 built: the global `knowledge-lookup` skill
  brings the four knowledge tools; in chat they come only once the skill is loaded (ADK `SkillToolset`, on
  demand), and workflow steps get them with the skill's text. The stage skills point to it; the design gains a
  `Knowledge tags` row that `hand_off_design` records with the feature. sdlc_ui cards for `knowledge_read`,
  `knowledge_sources`, `load_skill` and the hand-off's tags. Skill Library, User Agent and sdlc_ui concepts
  updated. Not deployed yet.
* **Update**: [DEC-0022](decisions/DEC-0022.md) milestones 4 and 5 built: Knowledge Search is knowledge_mcp, an
  MCP server at `/mcp` with `knowledge_search`, `knowledge_graph`, `knowledge_read` and `knowledge_sources`,
  each requiring `filter.tags` and showing only records that carry one of them; its HTTP routes are removed.
  user_agent_mcp relays the four tools as an MCP client with the caller's readable tags, narrows result tags to
  the caller's, and records a design's knowledge tags (the team's only) in its front matter, returned by
  `control_status`. The `knowledge` tool group gains the two new tools. Knowledge Search and user_agent_mcp
  concepts and READMEs updated. Not deployed: both ship together.
* **Update**: [DEC-0022](decisions/DEC-0022.md) milestone 3 built: every chunk, entity and edge carries its
  source's tags (declared and `source:<id>`), and each source's manifest entry lists them; tags are stamped on
  every run, on reused and carried records too, so a tag change re-embeds nothing; records written before tags
  read with their source's own tag. Ingest Pipeline and Knowledge Store concepts updated.
* **Update**: [DEC-0022](decisions/DEC-0022.md) milestone 2 built: `tags` on sources and `knowledge_tags` on
  teams, team roles, user groups and `system.yaml`; sources compile with their implicit `source:<id>`; the effective
  policy gains `knowledge_tags` (broad: `everyone` and every held tag; team: the team's and the role's tags,
  `everyone` only when listed) and derives the readable sources from them; `sources` lists and `everyone: true`
  still compile, as those tags, with deprecation warnings; warnings for tags on no source and sources no one
  reads; the example configuration uses tags. Access Policy and Configuration Registry concepts and the
  configuration docs updated.
* **Update**: [DEC-0022](decisions/DEC-0022.md) milestone 1 built: the graph lookup matches every word of a name in
  any field (name, path, description), ignoring case and separators, with exact names first; accepts search
  result IDs and file paths; an empty answer carries a `hint` with readable names sharing a word. user_agent_mcp
  passes the hint on, and sdlc_ui's graph card shows it. Knowledge Search concept updated.
* **Update**: [DEC-0022](decisions/DEC-0022.md) accepted and revised the same day: sources reached by tags
  (`tags` on sources, `knowledge_tags` on teams, roles and user groups; `everyone` in a team's context only when
  the team lists it; sources on teams deprecated); ingest stamps tags on every record; Knowledge Search becomes
  knowledge_mcp, an MCP server that knows no configuration and filters by tags; user_agent_mcp keeps the relay and
  sends the readable tags; the knowledge-lookup skill; the design records its knowledge tags for the event agents.
  NFR-ARCH-006, NFR-ARCH-004, FR-KNOW-001, FR-KNOW-002, FR-KNOW-003, FR-KNOW-004, FR-AUTHZ-004, FR-CFG-002,
  FR-SKILL-001 and FR-SDLC-003 changed; AGENTS.md's fixed decisions updated. Nine milestones.
  Open questions: the chat loads the skill on demand; event agents' knowledge is left to a later decision.

## 2026-11-30

* **Create**: [DEC-0022](decisions/DEC-0022.md), proposed: Knowledge Search becomes knowledge_mcp, the third MCP
  server, checking access itself; a global knowledge-lookup skill with its four tools; the relay removed from
  user_agent_mcp; the graph lookup by words, search IDs and paths, with a hint on no match. Six milestones.
* **Fix**: sdlc_ui's tool cards read MCP results from the `CallToolResult` ADK passes on (`structuredContent`, or the
  JSON in the first text block); every MCP card had shown 0 results, concepts or entries (FR-AGT-005).
* **Update**: workflow questions say what is decided, about which document, and what happens next: a `summary`
  for sdlc_ui and a `message` with answer hints for text-only surfaces. Review findings are ordered by severity,
  named by reviewer in words and grouped in sdlc_ui as must fix, should fix and minor; approvals show the
  document; recorded answers read as sentences; `keep` keeps a document as it is (FR-HUM-001, FR-SDLC-004).
* **Update**: [DEC-0020](decisions/DEC-0020.md) accepted (5-minute refresh, templates per team): FR-SKILL-001,
  FR-CFG-004, FR-CFG-002, FR-TEAM-002 and FR-KNOW-004 changed; FR-SKILL-002 (team context refresh) added; five
  milestones, not started.
* **Update**: [DEC-0021](decisions/DEC-0021.md) milestone 3 live on development: event_agent_mcp, the event
  gateway and both engines.
* **Update**: [DEC-0021](decisions/DEC-0021.md) milestones 1-2 built: reviews record their findings; a revision
  addresses them with optional feedback and reports each; the `revision` input. Concepts updated.
* **Update**: [DEC-0021](decisions/DEC-0021.md) accepted: FR-SDLC-006, FR-SDLC-007 and FR-SDLC-011 changed; three
  milestones.
* **Create**: [DEC-0021](decisions/DEC-0021.md), proposed: a revision of an implementation addresses the agents'
  open review findings, which the reviews record with the feature.
* **Create**: [DEC-0020](decisions/DEC-0020.md), proposed: per-team instructions addendum, global skill
  extensions and feature, design and plan templates in `config/env/<env>/teams/<team>/`, served by the MCP servers
  and refreshed when a chat's team scope is set, changed or cleared; payments sample in `config/env/example/`.
* **Fix**: the Code Workspace job runner follows the job's execution instead of its start operation, which
  event_agent_mcp may not read (403 after every successful run on development); event_agent_mcp may read executions
  of the Code Workspace job only (FR-SDLC-006).
* **Update**: [DEC-0019](decisions/DEC-0019.md) milestone 2 live on development: the event runner job; the Cloud
  Tasks queue removed.
* **Update**: [DEC-0019](decisions/DEC-0019.md) milestone 1 built: the event runner job hand-off, `run-job`, the
  per-team limit; `/run` and the Cloud Tasks queue client removed. Event Gateway concept updated.
* **Update**: [DEC-0019](decisions/DEC-0019.md) accepted: FR-TRIG-001 changed; two milestones.
* **Create**: [DEC-0019](decisions/DEC-0019.md), proposed: runs of the event agents start as Cloud Run job
  executions instead of Cloud Tasks, which may not be used for now.

## 2026-11-29

* **Update**: [DEC-0018](decisions/DEC-0018.md) fix: a design approved in chat is linked to Jira by its file on the
  feature's branch; a feature opened before DEC-0018 is named as such; the plan, implementation and design skills
  follow the one feature branch.
* **Update**: phase 5b milestone 7 applied to development ([DEC-0018](decisions/DEC-0018.md)): event_agent_mcp gets
  `SYSTEM_TOKEN_JIRA_CLOUD`; the `code-workspace-user` job, its service account and user mode retired. Code Workspace
  and Workspace Runner concepts updated.
* **Update**: phase 5b milestone 6 built ([DEC-0018](decisions/DEC-0018.md)): user_agent's request stages
  over A2A and `run_status`; the implementation requested after the feature's merge; sdlc_ui's cards. User Agent and
  sdlc_ui concepts updated.
* **Update**: phase 5b milestone 5 built ([DEC-0018](decisions/DEC-0018.md)): the event gateway names runs by
  facts, fans implementations out per planned repository, follows implementations with reviews, and serves `/a2a`
  requests. Event Gateway concept updated.
* **Update**: phase 5b milestone 4 built ([DEC-0018](decisions/DEC-0018.md)): ci_workflow_agent's `implement`
  after the feature's merge with feedback revisions, `security_review` and `quality_review`; skills
  `review-security-code` and `review-quality-code`; the `plan` workflow removed. CI Workflow Agent and Skill Library
  concepts updated.
* **Update**: phase 5b milestone 3 built ([DEC-0018](decisions/DEC-0018.md)): subscription `requesters` and
  `inputs`, the security and quality review subscriptions, team `reviews` settings; event_agent_mcp's review tools;
  GitHub review calls and Jira updates. Event Agent MCP, Connectors, Configuration Registry concepts updated.
* **Update**: phase 5b milestone 2 built ([DEC-0018](decisions/DEC-0018.md)): user_agent commits the design and
  the plans on the user's approval in chat and opens the feature's pull request (`finalize_feature`); its user
  implementation stages are retired. User Agent concept updated.
* **Update**: phase 5b milestone 1 built ([DEC-0018](decisions/DEC-0018.md)): one
  `agentic-sdlc/feature/<control-id>` branch per feature, approvals in chat, the feature's pull request into main;
  `ci_plan` removed and `ci_implement` started by the feature's merge; Control Repository, user_agent_mcp, Code
  Workspace concepts updated.
* **Update**: [DEC-0018](decisions/DEC-0018.md) accepted: FR-SDLC-002, FR-SDLC-003, FR-SDLC-005,
  FR-SDLC-006, FR-SDLC-007, FR-SDLC-011, FR-SDLC-012, FR-SDLC-013, FR-TRIG-001 and FR-AGT-004 changed; phase 5b
  planned in seven milestones.
* **Create**: [DEC-0018](decisions/DEC-0018.md), proposed: phase 5b, one `agentic-sdlc/feature/<control-id>` branch
  per feature approved in chat and merged to main once the plan is final; the plan in user_agent, the implementation
  and the security and quality reviews on ci_workflow_agent, requested by user_agent over A2A through the event gateway.
* **Update**: phase 4b live on development ([DEC-0017](decisions/DEC-0017.md)): the design flow checked from Gemini
  Enterprise by the user; the `implementation` tool group added to the `gemini_enterprise` surface, and a plan taken
  to an implementation pull request from Gemini Enterprise; its chats labelled Gemini Enterprise in sdlc_ui.
* **Update**: phase 4b milestone 2 built ([DEC-0017](decisions/DEC-0017.md)): the A2A router; A2A Router and Gemini
  Enterprise Agent concepts updated.
* **Update**: phase 4b milestone 1 built ([DEC-0017](decisions/DEC-0017.md)): A2A surfaces in configuration and the
  origin surface narrowing a session's tools.
* **Update**: [DEC-0017](decisions/DEC-0017.md) accepted: FR-SURF-002, FR-SURF-003, FR-SURF-005 (no longer
  parked) and FR-IDN-001 changed; phase 4b planned in three milestones.
* **Create**: [DEC-0017](decisions/DEC-0017.md), proposed: phase 4b, one public A2A router for every A2A surface
  (Gemini Enterprise first); it verifies the user's Google token and forwards the user as sdlc_ui does.

## 2026-11-28

* **Update**: phase 5a milestone 10 live on development; the exit gate of [DEC-0016](decisions/DEC-0016.md)
  passed (the user's check). The retirement of `ci_plan` and `ci_implement`, and the real webhook on the control
  repository, are deferred until the user decides.
* **Update**: [DEC-0016](decisions/DEC-0016.md): user runs moved to `artifacts/user-runs/<user>/` (so the user job
  sees no user's own artifacts), and the built tool names recorded; phase 5a milestone 10 infrastructure.
* **Update**: phase 5a milestone 9 built ([DEC-0016](decisions/DEC-0016.md)): user_agent's plan and
  implementation workflows; user_agent satisfies FR-SDLC-006.
* **Create**: [Workspace Runner](components/workspace-runner.md), `libs/sdlc_workspace`.
* **Update**: phase 5a milestone 8 built ([DEC-0016](decisions/DEC-0016.md)): user_agent_mcp's implementation tools,
  the Code Workspace's credential-free user mode, and the plan and implementation rules shared in Control Repository.
* **Update**: phase 5a milestone 7 built ([DEC-0016](decisions/DEC-0016.md)): simulated events (FR-TRIG-006)
  from sdlc_ui's Events page through the gateway's `/simulate`, with `simulation.teams` in `system.yaml`.
* **Update**: [DEC-0016](decisions/DEC-0016.md) accepted: FR-SDLC-005, FR-SDLC-006 and FR-TRIG-001 changed;
  FR-TRIG-006 (simulated events) added; phase 5a gains milestones 7 to 10.
* **Create**: [DEC-0016](decisions/DEC-0016.md), proposed: plan and implement move to user_agent as stages run with the
  user, built in a credential-free Code Workspace job; sdlc_ui simulates events for the event agents until the
  webhooks are set up.

## 2026-11-26

* **Update**: phase 5a milestone 5 built ([DEC-0015](decisions/DEC-0015.md)): ci_workflow_agent's `plan` and
  `implement` workflows, the skills `implementation-plan` and `implementation`, and `libs/sdlc_adk` shared with
  user_agent; event_agent_mcp's `feature_status` lists the feature's open pull requests.
* **Update**: phase 5a milestone 4 built ([DEC-0015](decisions/DEC-0015.md)): the Code Workspace job. `workspace`
  on a repository entry is setup, build and test only (one platform image for now; DEC-0015 says so).
* **Update**: phase 5a milestone 3 built ([DEC-0015](decisions/DEC-0015.md)): event_gateway verifies GitHub webhooks,
  triages them against the subscriptions, deduplicates deliveries and hands each matched run to Cloud Tasks; `/run`
  starts and follows it on the event agents' Agent Runtime.
* **Update**: phase 5a milestone 2 built ([DEC-0015](decisions/DEC-0015.md)): event_agent_mcp with the system
  identity (`identify_system`), runs named by team and subscription, the write gate per subscription and the plan,
  Code Workspace, implementation and comment tools; connectors gain pull requests from an existing branch, comments
  and clone URLs, and Bitbucket Cloud branches start from their base.
* **Create**: [Control Repository](components/control-repository.md) (`libs/sdlc_control`), the control repository's
  rules shared by both MCP servers. Phase 5a milestone 1 built ([DEC-0015](decisions/DEC-0015.md)):
  `subscriptions.yaml`, `env/<env>/system.yaml`, system surfaces, `workspace` on repositories, `system_policy` and
  the system identity's row in the permission diff.
* **Update**: [DEC-0015](decisions/DEC-0015.md) accepted: FR-TRIG-001, FR-TRIG-003, FR-SDLC-006, FR-CONN-004,
  FR-IDN-004 and FR-AGT-004 changed; phase 5 split into 5a and 5b.
* **Create**: [DEC-0015](decisions/DEC-0015.md), proposed: phase 5a, from a merged design to plan and implementation
  pull requests on the feature branches, through a public event gateway, Cloud Tasks, event_agent_mcp with a machine
  user's PAT, and the Code Workspace; 5b holds the review workflows.
* **Update**: [DEC-0014](decisions/DEC-0014.md) accepted and built: private Bitbucket Cloud and Data Center git
  sources, with `credential_scheme` and `credential_username`; FR-KNOW-001 gains a criterion.
* **Create**: [DEC-0014](decisions/DEC-0014.md), proposed: private Bitbucket knowledge sources; a git source may
  declare its token's sign-in scheme and username, with defaults by host.
* **Update**: [DEC-0013](decisions/DEC-0013.md) built: feature branches on the control and target repositories opened
  on the user's approval in chat; Epic, Feature and User Stories (sub-tasks) in Jira, reusing open issues and
  creating a proposed epic only on confirmation; design pull requests into the feature branch and approvals checked
  there. FR-SDLC-001, -002, -003, -005, -006, -013 and FR-HUM-005 changed.
* **Add**: [DEC-0013](decisions/DEC-0013.md), accepted by the user, with their choices: features approved in chat open a
  feature branch on the control and target repositories; Epic → Feature → User Stories (sub-tasks) in Jira, reusing
  open issues and suggesting a missing epic; later pull requests merge into the feature branch and are approved there.
* **Update**: estimates: a feature has a high-level T-shirt size and each story has story points
  ([FR-SDLC-002](requirements/functional/FR-SDLC-002.md) changed); the features skill drafts them, the readiness
  reviewer checks them, and Jira gets a size label and the story points field (found by name or configured).

## 2026-11-25

* **Update**: no publish loop: `publish_feature` retries with an approved feature's control ID (no new pull request),
  a failure after approval returns that ID, and the agent is told never to publish the same feature again. Jira
  issues are not created twice (a feature of the same type and summary is returned instead); the same rule is written
  down for Confluence pages (FR-SDLC-002, FR-SDLC-013).
* **Update**: no duplicate pull requests: before opening one on the control repository, user_agent_mcp lists the open
  ones and returns an open one for the same artifact instead (the workflows wait on it); `control_pull_requests` and
  `repo_pull_requests` list open pull requests, and the agent's instructions and skills check them before any pull
  request is raised. FR-SDLC-013 and FR-SDLC-006 (for ci_workflow_agent's target repositories) changed.
* **Update**: the review ends after one clean round ([FR-SDLC-004](requirements/functional/FR-SDLC-004.md) changed,
  the user's choice), and a drafter reads at most 10 files and lists at most 5 folders per draft
  ([user_agent](components/user-agent.md)): a design run took over 15 minutes.
* **Update**: [sdlc_ui](components/sdlc-ui.md)'s Cloud Run request timeout is 15 minutes for now (the user's choice; 60 minutes briefly): a chat run streams through
  one request, and a design workflow ran past the default five minutes and was cut while drafting.
* **Update**: [sdlc_ui](components/sdlc-ui.md): tool cards summarise each call from its result (what it touched and
  what came of it, errors in plain words, items, previews and links to inspect); a running workflow shows its stage
  (drafting, reviewers done, revising, waiting), sent by the BFF as the agent's state.
* **Update**: [user_agent](components/user-agent.md): the seven reviewers use `gemini-3.5-flash` (`SDLC_REVIEW_MODEL`),
  the chat, drafting and revising keep `gemini-3.8-flash`, both in `eu` (the user's choice: `gemini-3.8-flash` is the
  latest model there, the 3.5 family the faster one).
* **Update**: [Connectors](components/connectors.md): a rejected request names the fields it got wrong (never their
  values). [user_agent_mcp](components/user-agent-mcp.md): a failed Jira creation no longer blocks a retry; a partial
  one is refused with the keys it created.
* **Update**: [user_agent](components/user-agent.md) retries model calls on 429 and 5xx with backoff and runs at
  most three reviewers at once (Gemini answered 503 and failed design runs); [sdlc_ui](components/sdlc-ui.md)
  closes a failed run's open tool cards and says why, uses its own colour tokens (CopilotKit's --muted and
  --accent had made list markers, links and secondary text unreadable), and widens the answer column.
* **Update**: [sdlc_ui](components/sdlc-ui.md): tool calls as concise cards, knowledge queries collapsed with their
  results; elapsed time per answer and per turn.
* **Update**: [GCP Foundation](components/gcp-foundation.md): Cloud NAT on the platform subnet, so user_agent_mcp
  (all egress through the VPC) reaches GitHub, Bitbucket and Atlassian; connection checks failed without it.
* **Update**: connection tokens are checked when saved (a refused token is not stored) and can be tested again
  from the Connections page ([user_agent_mcp](components/user-agent-mcp.md), [sdlc_ui](components/sdlc-ui.md)).
* **Update**: 4a milestones 3 and 4 deployed to development with the first real team; the knowledge refresh added
  its repository. Fixes found on the way: user_agent_mcp declares PyYAML, the user_agent engine reads its packaged
  skills, and the chat takes the page's colours.
* **Update**: a team's `control_repo` may have any `org/repo` name (such as `<org>/sdlc-control`), the user's
  choice; no two teams share one.
* **Update**: Jira status gates removed, the user's change: no workflow depends on a Feature's status (In Design,
  In Development); approval on the team's control repository is the only gate. FR-SDLC-002, FR-SDLC-003,
  FR-SDLC-006 and [DEC-0012](decisions/DEC-0012.md) changed; `design_status` and `development_status` leave the
  team configuration.
* **Update**: 4a milestone 4: [sdlc_ui](components/sdlc-ui.md) team chats and workflow questions answered in the
  chat. Built: FR-HUM-001, FR-KNOW-004. `design_path` on product repositories is optional.
* **Update**: [DEC-0012](decisions/DEC-0012.md) accepted by the user; [DEC-0008](decisions/DEC-0008.md) superseded.
  FR-SDLC-001, FR-SDLC-002, FR-SDLC-003, FR-SDLC-005, FR-SDLC-006, FR-SDLC-010, FR-SDLC-012, FR-TRIG-003 and
  FR-HUM-005 changed to the control repository; new [FR-SDLC-013](requirements/functional/FR-SDLC-013.md).
  4a milestone 3: the control repository tools and gated Jira writes in
  [user_agent_mcp](components/user-agent-mcp.md), their [Connectors](components/connectors.md) support, and the
  workflows in [user_agent](components/user-agent.md). Built: FR-SDLC-002, FR-SDLC-003, FR-SDLC-004,
  FR-SDLC-005, FR-SDLC-013.
* **Update**: [Configuration Registry](components/configuration-registry.md): a user group can list `teams`
  (or one team role); their members join the group, for their own runs only (membership, not team grants).
* **Update**: [Configuration Registry](components/configuration-registry.md): teams and sources can be one
  YAML file each, `env/<env>/teams/<id>.yaml` and `env/<env>/sources/<id>.yaml`; the example environment uses
  them.
* **Update**: [Configuration Registry](components/configuration-registry.md): teams, user groups and knowledge
  sources, with what they are given, are environment configuration in `config/env/<env>/`; shared files keep only
  tool groups, surfaces, limits, providers and platform settings. The shared/environment merge is gone. Access is
  unchanged in every environment.
* **Update**: [Configuration Registry](components/configuration-registry.md): `grants.yaml` is gone. Teams (and
  their roles) and user groups list the `tool_groups` and `sources` they are given; `everyone: true` on a tool group
  or source gives it to everyone. The compiled bundle keeps its list of grants, so access is unchanged (the
  permission diff between the old and new layout is empty in every environment). Environment files: teams, user
  groups and sources.
* **Update**: [Configuration Registry](components/configuration-registry.md): team systems move from
  `env/<env>/systems.yaml` into `systems` in `teams.yaml`, with the team's control repository (`control_repo`, an `org/repo` name that
  identifies the team) and lists of Jira projects, Confluence spaces and repositories, each with one default; `teams.yaml`,
  `sources.yaml` and `grants.yaml` may have environment files merged by ID. [DEC-0012](decisions/DEC-0012.md)
  revised with the user: drafts stay the user's own artifacts; sdlc-control gates and records only writes to
  Jira, Confluence and repositories, and only steps that start from published items check it.
* **Add**: [DEC-0012](decisions/DEC-0012.md), proposed: each team's `sdlc-control` repository holds every
  feature, design specification and implementation plan, approved by a merged pull request, before agents write to
  Jira, Confluence or product repositories, and records the results of those writes; with the user's choices.
* **Update**: 4a milestone 2: the [Skill Library](components/skill-library.md)'s stage skills and seven
  fresh-context reviewers in `skills/`, the reviewers adapted from EGM (Apache-2.0).
* **Update**: Phase 4 split into 4a (design flow in sdlc_ui) and 4b (A2A router and Gemini Enterprise), the
  user's choice. 4a milestone 1: [Connectors](components/connectors.md) for Jira, GitHub and Bitbucket in both
  editions, teams' systems per environment in the [Configuration Registry](components/configuration-registry.md),
  and Jira and repository tools in [user_agent_mcp](components/user-agent-mcp.md) with argument constraints.
  FR-AUTHZ-003 built.
* **Update**: Phase 3 deployed to development: [user_agent](components/user-agent.md) on
  [Agent Runtime](components/agent-runtime.md) and [sdlc_ui](components/sdlc-ui.md) behind IAP. The user
  confirmed chat and artifacts in the browser.

## 2026-11-24

* **Update**: Phase 3 code: [user_agent](components/user-agent.md) on [Agent Runtime](components/agent-runtime.md)
  (chat with cited knowledge answers, the session's user forwarded to user_agent_mcp) and
  [sdlc_ui](components/sdlc-ui.md) (IAP-verified user, chats as runtime sessions, CopilotKit with AG-UI,
  artifacts and connections pages). FR-AGT-005 and FR-WFL-009 partly built: Gemini Enterprise, workflows and
  waiting runs come later.
* **Update**: Phase 2 deployed to development: the knowledge refresh as one Cloud Build run
  ([Ingest Pipeline](components/ingest-pipeline.md)), [Knowledge Search](components/knowledge-search.md) with
  internal ingress, [user_agent_mcp](components/user-agent-mcp.md) with VPC egress. NFR-ARCH-004 built.
* **Add**: [DEC-0011](decisions/DEC-0011.md), accepted by the user, with their choices: git and folder sources,
  access by source ID without a classification ceiling yet, structural and Gemini-extracted graph,
  `gemini-embedding-001`. Phase 2 code: [Ingest Pipeline](components/ingest-pipeline.md),
  [Knowledge Store](components/knowledge-store.md) (library `sdlc_knowledge`),
  [Knowledge Search](components/knowledge-search.md), knowledge tools and run teams in
  [user_agent_mcp](components/user-agent-mcp.md), sources in [Access Policy](components/access-policy.md) and
  [Configuration Registry](components/configuration-registry.md). Built: FR-KNOW-001, FR-KNOW-002, FR-KNOW-003.
  Partly built and still planned: FR-AUTHZ-004 (no ceiling), FR-KNOW-004 (the confirmation comes with workflow
  runs).
* **Update**: [FR-CFG-002](requirements/functional/FR-CFG-002.md) built: `sdlc-config diff` in the
  [Configuration Registry](components/configuration-registry.md), computed with the Access Policy and shown by CI.
* **Update**: [user_agent_mcp](components/user-agent-mcp.md) deployed to development: one Cloud Storage volume per
  allowed prefix, IAM conditions also naming the prefixes as folders, ingress `all` until sdlc_ui runs there.
* **Add**: [DEC-0010](decisions/DEC-0010.md), accepted by the user: for now sdlc_ui forwards the user from the verified IAP
  assertion and user_agent_mcp trusts only declared callers' service accounts; membership is declared in
  `users.yaml`, not read from Cloud Identity groups. [FR-TEAM-001](requirements/functional/FR-TEAM-001.md)
  rewritten for configured membership; notes on FR-IDN-002 and FR-SURF-003. [Identity](components/identity.md),
  [Directory](components/directory.md), [user_agent_mcp](components/user-agent-mcp.md),
  [sdlc_ui](components/sdlc-ui.md), [Agent Runtime](components/agent-runtime.md) and
  [Configuration Registry](components/configuration-registry.md) updated to match.
* **Update**: Phase 1 code. Realisation of [Identity](components/identity.md),
  [Access Policy](components/access-policy.md), [Directory](components/directory.md),
  [Configuration Registry](components/configuration-registry.md), [user_agent_mcp](components/user-agent-mcp.md)
  and [Artifact Store](components/artifact-store.md) brought to what was built; the three libraries got their
  folders. Built: FR-IDN-001, FR-AUTHZ-001, FR-AUTHZ-006, FR-CFG-001, FR-CFG-003, FR-ART-002, NFR-SEC-002,
  NFR-AUD-002. Partly built and still planned: FR-IDN-002, FR-IDN-003, FR-AUTHZ-002, FR-AUTHZ-003 (no argument
  constraints yet), FR-AUTHZ-005, FR-AUTHZ-007, FR-AUTHZ-008, FR-CFG-004, FR-CFG-005, FR-ART-001, FR-CONN-001,
  FR-CONN-005, FR-MDL-002, FR-TEAM-001, NFR-AUD-001.

## 2026-11-22

* **Create**: Initial specification on OKF 0.3: [conventions](conventions.md), the [component catalogue](components/index.md) (28 components in 7 layers), [requirements](requirements/index.md) (109 functional and non-functional), decisions [DEC-0001](decisions/DEC-0001.md) to [DEC-0009](decisions/DEC-0009.md), the generated [traceability](traceability.md) matrix, and a MkDocs site built from `spec/`.
