# Configuration reference

Every attribute of every configuration file, generated from the JSON Schemas in `config/schemas/` (the source of
truth; `sdlc-config validate` applies them). `<id>` stands for a map key you choose (a tool group, surface, team,
user group, source or subscription ID; for `users`, the user's email). `[]` marks a list item. Patterns are the
schema's regular expressions.

How the files work together, and how to publish and activate them: [Configuration](README.md). Complete examples:
[samples](samples.md).

## platform

File: `config/platform.yaml`. Schema: [`config/schemas/platform.schema.json`](../../config/schemas/platform.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `version` | `1` | yes |  |
| `artifacts` | object | yes |  |
| `artifacts.max_bytes` | integer (1..) | yes |  |
| `artifacts.content_types` | list of string | yes |  |

## tool_groups

File: `config/tool_groups.yaml`. Schema: [`config/schemas/tool_groups.schema.json`](../../config/schemas/tool_groups.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `tool_groups` | map of object | yes |  |
| `tool_groups.<id>.description` | string | yes |  |
| `tool_groups.<id>.tools` | list of string (pattern `^[a-z][a-z0-9_]*$`) | yes |  |
| `tool_groups.<id>.everyone` | boolean |  | true: given to everyone. false or left out: only to the teams, team roles and user groups that list it. |

## surfaces

File: `config/surfaces.yaml`. Schema: [`config/schemas/surfaces.schema.json`](../../config/schemas/surfaces.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `surfaces` | map of object | yes |  |
| `surfaces.<id>.description` | string | yes |  |
| `surfaces.<id>.tool_groups` | list of string (pattern `^[a-z][a-z0-9_-]*$`) | yes |  |
| `surfaces.<id>.system` | boolean |  | true: a surface of unattended runs, used only by the system identity (env/<env>/system.yaml), never by users (DEC-0015). |
| `surfaces.<id>.a2a` | boolean |  | true: a surface reached through the A2A router; its users' Google tokens are issued to the OAuth clients under identity.clients.<surface> and verified at the router (DEC-0017). |

## limits

File: `config/limits.yaml`. Schema: [`config/schemas/limits.schema.json`](../../config/schemas/limits.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `rate_limits` | object | yes |  |
| `rate_limits.tool_calls` | object | yes |  |
| `rate_limits.tool_calls.per_user_per_minute` | integer (1..) | yes |  |
| `rate_limits.tool_calls.per_team_per_minute` | integer (1..) | yes |  |
| `rate_limits.tool_calls.overrides` | list of object |  |  |
| `rate_limits.tool_calls.overrides[].id` | string (pattern `^[a-z][a-z0-9_-]*$`) | yes |  |
| `rate_limits.tool_calls.overrides[].to` | object | yes |  |
| `rate_limits.tool_calls.overrides[].to.everyone` | `true` |  |  |
| `rate_limits.tool_calls.overrides[].to.teams` | list of string (pattern `^[a-z][a-z0-9_-]*(:[a-z][a-z0-9_-]*)?$`) |  |  |
| `rate_limits.tool_calls.overrides[].to.user_groups` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  |  |
| `rate_limits.tool_calls.overrides[].per_user_per_minute` | integer (1..) | yes |  |

## providers

File: `config/providers.yaml`. Schema: [`config/schemas/providers.schema.json`](../../config/schemas/providers.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `providers` | map of object | yes |  |
| `providers.<id>.name` | string | yes |  |
| `providers.<id>.system` | `"github"` \| `"bitbucket"` \| `"jira"` \| `"confluence"` | yes |  |
| `providers.<id>.edition` | `"cloud"` \| `"data_center"` | yes |  |
| `providers.<id>.base_url` | string (pattern `^https://`) |  |  |

## subscriptions

File: `config/subscriptions.yaml`. Schema: [`config/schemas/subscriptions.schema.json`](../../config/schemas/subscriptions.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `subscriptions` | map of object | yes |  |
| `subscriptions.<id>.description` | string | yes |  |
| `subscriptions.<id>.agent` | `"ci_workflow_agent"` \| `"operations_agent"` | yes |  |
| `subscriptions.<id>.workflow` | string (pattern `^[a-z][a-z0-9_-]*$`) | yes |  |
| `subscriptions.<id>.event` | object | yes |  |
| `subscriptions.<id>.event.provider` | `"github"` \| `"bitbucket_cloud"` \| `"bitbucket_dc"` \| `"jira_cloud"` \| `"jira_dc"` \| `"google_cloud"` | yes |  |
| `subscriptions.<id>.event.type` | string (pattern `^[a-z_:]+$`) | yes | The provider's event name, for example pull_request; for google_cloud one of alert, deployment, job_execution (DEC-0030). |
| `subscriptions.<id>.event.action` | string (pattern `^[a-z_]+$`) or list of string (pattern `^[a-z_]+$`) |  | Optional: the event's action, for example closed, or a list of them. |
| `subscriptions.<id>.filters` | object |  | Required for a repository provider's events; none for google_cloud, whose team is the one declaring the service or job. |
| `subscriptions.<id>.filters.repository` | `"control_repo"` \| `"repository"` \| `"any"` |  | Which of a team's repositories the event must come from: its control repository, one of its product repositories, or either. Required for a repository provider's events; not given for google_cloud. |
| `subscriptions.<id>.filters.merged` | boolean |  |  |
| `subscriptions.<id>.filters.base_branch` | string |  | A regular expression the target branch must match. |
| `subscriptions.<id>.filters.head_branch` | string |  | A regular expression the source branch must match; named groups become run inputs (control_id, repo, kind, fingerprint). |
| `subscriptions.<id>.writes` | list of string (pattern `^[a-z][a-z0-9_]*$`) | yes | The tools this workflow may call without approval; it may call no other write tool, and a workflow with none cannot be triggered. |
| `subscriptions.<id>.limits` | object |  |  |
| `subscriptions.<id>.limits.minutes` | integer (1..25) |  |  |
| `subscriptions.<id>.limits.workspace_runs` | integer (0..10) |  |  |
| `subscriptions.<id>.limits.file_reads` | integer (1..200) |  |  |
| `subscriptions.<id>.enabled` | boolean |  | Default true; false keeps the subscription declared but matches nothing. |
| `subscriptions.<id>.requesters` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  | The surfaces whose declared callers may request this run over A2A for a member of the team (DEC-0018); none: only events start it. |
| `subscriptions.<id>.delay_minutes` | integer (1..20) |  | Only for google_cloud events: the event runner waits this long before calling the agent, so a health check sees traffic after a rollout (DEC-0030). With limits.minutes at most 25 together (an execution lasts 30). |
| `subscriptions.<id>.inputs` | list of `"repo"` \| `"feedback"` \| `"revision"` |  | What a request may add to the event's facts: one target repository (repo), the user's feedback on an open pull request (feedback), or a revision's own token (revision); either makes the run a revision (DEC-0021). |

## identity

File: `config/env/<env>/identity.yaml`. Schema: [`config/schemas/identity.schema.json`](../../config/schemas/identity.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `mode` | `"caller_token"` \| `"trusted_header"` \| `"oauth"` | yes | How user_agent_mcp learns who the user is (DEC-0010). |
| `allowed_domains` | list of string (pattern `^[a-z0-9.-]+\.[a-z]+$`) | yes |  |
| `callers` | map of list of string |  | Per surface, the service accounts (email or unique ID) that may forward a user. |
| `clients` | map of list of string |  | Mode oauth: per surface, the OAuth client IDs users' tokens may be issued to. |

## users

File: `config/env/<env>/users.yaml`. Schema: [`config/schemas/users.schema.json`](../../config/schemas/users.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `users` | map of object | yes |  |
| `users.<id>.teams` | list of string (pattern `^[a-z][a-z0-9_-]*(:[a-z][a-z0-9_-]*)?$`) |  | A team (its member role) or team:role. |
| `users.<id>.user_groups` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  |  |

## blocked

File: `config/env/<env>/blocked.yaml`. Schema: [`config/schemas/blocked.schema.json`](../../config/schemas/blocked.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `blocked` | list of object | yes |  |
| `blocked[].user_id` | string (pattern `^[0-9]+$`) |  |  |
| `blocked[].email` | string (pattern `^[^@\s]+@[^@\s]+\.[^@\s]+$`) |  |  |
| `blocked[].reason` | string | yes |  |

## teams

File: `config/env/<env>/teams.yaml or teams/<id>.yaml`. Schema: [`config/schemas/teams.schema.json`](../../config/schemas/teams.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `teams` | map of object | yes |  |
| `teams.<id>.name` | string | yes |  |
| `teams.<id>.description` | string | yes |  |
| `teams.<id>.roles` | list of string (pattern `^[a-z][a-z0-9_-]*$`) | yes |  |
| `teams.<id>.systems` | object |  | The team's systems: Jira projects, Confluence spaces and product repositories, each list with one default, its control repository (DEC-0012), and the Google Cloud services and jobs it runs (DEC-0030). Usually set per environment in env/<env>/teams.yaml. |
| `teams.<id>.systems.jira` | list of object |  | The team's Jira projects; tools reach only these. |
| `teams.<id>.systems.jira[].provider` | string (pattern `^[a-z][a-z0-9_-]*$`) | yes |  |
| `teams.<id>.systems.jira[].base_url` | string (pattern `^https://[^\s/]+(/[^\s]*)?$`) | yes |  |
| `teams.<id>.systems.jira[].project` | string (pattern `^[A-Z][A-Z0-9_]{0,19}$`) | yes |  |
| `teams.<id>.systems.jira[].feature_type` | string |  | Default Story: the feature, under its epic. |
| `teams.<id>.systems.jira[].story_type` | string |  | Default Sub-task (Subtask in team-managed projects): the user stories, under the feature. |
| `teams.<id>.systems.jira[].story_link` | `"parent"` \| `"issue_link"` |  | How a story joins its feature. Default parent. |
| `teams.<id>.systems.jira[].default` | boolean |  | The team's default of this kind. Exactly one when the list has more than one entry. |
| `teams.<id>.systems.jira[].story_points_field` | string (pattern `^customfield_[0-9]{1,8}$`) |  | The story points field, such as customfield_10016. Found by name when left out. |
| `teams.<id>.systems.jira[].epic_type` | string |  | Default Epic. |
| `teams.<id>.systems.jira[].issue_types` | object |  | The Jira issue type of a confirmed operations record, by its kind (DEC-0030). Default incident: Task, bug: Bug. |
| `teams.<id>.systems.jira[].issue_types.incident` | string |  |  |
| `teams.<id>.systems.jira[].issue_types.bug` | string |  |  |
| `teams.<id>.systems.confluence` | list of object |  | The team's Confluence spaces, each optionally narrowed to a parent page that new pages go under. |
| `teams.<id>.systems.confluence[].provider` | string (pattern `^[a-z][a-z0-9_-]*$`) | yes |  |
| `teams.<id>.systems.confluence[].base_url` | string (pattern `^https://[^\s/]+(/[^\s]*)?$`) | yes | The site: https://<site>.atlassian.net/wiki, or the Data Center server. |
| `teams.<id>.systems.confluence[].space` | string (pattern `^[A-Za-z0-9_~-]{1,255}$`) | yes | The space key. |
| `teams.<id>.systems.confluence[].parent_page` | string (pattern `^[0-9]{1,20}$`) |  | The ID of the page new pages go under; the space's home page if left out. |
| `teams.<id>.systems.confluence[].default` | boolean |  | The team's default of this kind. Exactly one when the list has more than one entry. |
| `teams.<id>.systems.repositories` | list of object |  | The product repositories the team may target. |
| `teams.<id>.systems.repositories[].provider` | string (pattern `^[a-z][a-z0-9_-]*$`) | yes |  |
| `teams.<id>.systems.repositories[].repo` | string (pattern `^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`) | yes | owner/name (GitHub), workspace/slug (Bitbucket Cloud) or PROJECT/slug (Bitbucket Data Center). |
| `teams.<id>.systems.repositories[].base_url` | string (pattern `^https://[^\s/]+(/[^\s]*)?$`) |  | Data Center: the server. Cloud: the provider's. |
| `teams.<id>.systems.repositories[].default_branch` | string |  | Default main. |
| `teams.<id>.systems.repositories[].design_path` | string (pattern `^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*$`) |  | Optional: where design documents live in this repository, for reading. |
| `teams.<id>.systems.repositories[].default` | boolean |  | The team's default of this kind. Exactly one when the list has more than one entry. |
| `teams.<id>.systems.repositories[].workspace` | object |  | How the Code Workspace builds and tests this repository, in the platform's image (Python and Node.js) (DEC-0015). Without it, implementation pull requests are proven by the repository's own CI alone. |
| `teams.<id>.systems.repositories[].workspace.setup` | list of string |  | Run once after checkout, for example installing dependencies. |
| `teams.<id>.systems.repositories[].workspace.build` | list of string |  | Shell commands, run in order from the repository root; the first that fails stops the run. |
| `teams.<id>.systems.repositories[].workspace.test` | list of string | yes | Shell commands, run in order from the repository root; the first that fails stops the run. |
| `teams.<id>.systems.repositories[].workspace.lock` | object |  | Regenerates the repository's lockfiles when a change set touches one of its manifests, after the change set is applied and before the commit (DEC-0027). Only the lockfiles listed in files join the commit, and a change set may not write them itself. |
| `teams.<id>.systems.repositories[].workspace.lock.when` | list of string (pattern `^(?!/)(?!.*[.][.])[A-Za-z0-9_.*?@+/-]+$`) | yes | The manifests whose change runs the step, as globs from the repository root (* also crosses folders), for example package.json. |
| `teams.<id>.systems.repositories[].workspace.lock.run` | list of string | yes | The commands that regenerate the lockfiles, for example npm install --package-lock-only --ignore-scripts. |
| `teams.<id>.systems.repositories[].workspace.lock.files` | list of string (pattern `^(?!/)(?!.*[.][.])[A-Za-z0-9_.*?@+/-]+$`) | yes | The lockfiles the commands may change, as globs from the repository root, for example package-lock.json; any other change they make is discarded. A glob that also matches a manifest in when is refused. |
| `teams.<id>.systems.control_repo` | object |  | The team's sdlc-control repository: approved artifacts and the record of agent writes (DEC-0012). Any org/repo, such as example-org/sdlc-control; no two teams share one. |
| `teams.<id>.systems.control_repo.provider` | string (pattern `^[a-z][a-z0-9_-]*$`) | yes |  |
| `teams.<id>.systems.control_repo.repo` | string (pattern `^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`) | yes | owner/name (GitHub), workspace/slug (Bitbucket Cloud) or PROJECT/slug (Bitbucket Data Center). |
| `teams.<id>.systems.control_repo.base_url` | string (pattern `^https://[^\s/]+(/[^\s]*)?$`) |  | Data Center: the server. |
| `teams.<id>.systems.control_repo.branch` | string |  | Default main. |
| `teams.<id>.systems.control_repo.system_accounts` | list of string |  | Accounts of system identities on the provider; a merge by one of them does not approve. Optional: without any, every merge approves and the repository's branch rules decide who may merge (DEC-0029). |
| `teams.<id>.systems.google_cloud` | list of object |  | The Cloud Run services and jobs the team runs, per project and region; their alerts, revisions and job executions start operations_agent's runs for this team (DEC-0030). A service or job is declared by one team only. Each entry lists services, jobs or both. |
| `teams.<id>.systems.google_cloud[].project` | string (pattern `^[a-z][a-z0-9-]{4,28}[a-z0-9]$`) | yes | The Google Cloud project ID. |
| `teams.<id>.systems.google_cloud[].region` | string (pattern `^[a-z]+-[a-z]+[0-9]+$`) | yes | The region, such as europe-west3. |
| `teams.<id>.systems.google_cloud[].services` | list of string (pattern `^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$`) |  | Cloud Run service names. |
| `teams.<id>.systems.google_cloud[].jobs` | list of string (pattern `^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$`) |  | Cloud Run job names. |
| `teams.<id>.systems.google_cloud[].source_repo` | string (pattern `^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`) |  | Optional: one of the team's repositories that the images are built from, tagged with its commits; a deployment's outcome is posted on the commit there. |
| `teams.<id>.tool_groups` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  | Tool groups given to the members (FR-AUTHZ-007). |
| `teams.<id>.sources` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  | Deprecated (DEC-0022): use knowledge_tags. Each listed source is read through its implicit tag source:<id>. |
| `teams.<id>.knowledge_tags` | list of string (pattern `^[a-z0-9]+(-[a-z0-9]+)*$`) |  | Knowledge tags given to the members (DEC-0022): they read every source carrying one of these tags. `everyone` here puts sources tagged everyone in this team's context. |
| `teams.<id>.role_grants` | map of object |  | Further tool groups and knowledge tags for one role of the team, such as lead. |
| `teams.<id>.role_grants.<id>.tool_groups` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  | Tool groups given to the members (FR-AUTHZ-007). |
| `teams.<id>.role_grants.<id>.sources` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  | Deprecated (DEC-0022): use knowledge_tags. Each listed source is read through its implicit tag source:<id>. |
| `teams.<id>.role_grants.<id>.knowledge_tags` | list of string (pattern `^[a-z0-9]+(-[a-z0-9]+)*$`) |  | Knowledge tags given to the members (DEC-0022): they read every source carrying one of these tags. `everyone` here puts sources tagged everyone in this team's context. |
| `teams.<id>.reviews` | object |  | The security and quality reviews of the team's pull requests (FR-SDLC-007, FR-SDLC-011, FR-SDLC-012, DEC-0018). |
| `teams.<id>.reviews.security` | object |  |  |
| `teams.<id>.reviews.security.jira_min_severity` | `"blocker"` \| `"major"` \| `"minor"` \| `"info"` |  | Findings at or above this become a Jira task (default major). |
| `teams.<id>.reviews.quality` | object |  |  |
| `teams.<id>.reviews.quality.jira_min_severity` | `"blocker"` \| `"major"` \| `"minor"` \| `"info"` |  | Findings at or above this become a Jira task (default major). |
| `teams.<id>.reviews.quality.max_minor_comments` | integer (0..50) |  | Default 5. |

## user_groups

File: `config/env/<env>/user_groups.yaml`. Schema: [`config/schemas/user_groups.schema.json`](../../config/schemas/user_groups.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `user_groups` | map of object | yes |  |
| `user_groups.<id>.description` | string | yes |  |
| `user_groups.<id>.tool_groups` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  | Tool groups given to the members (FR-AUTHZ-007). |
| `user_groups.<id>.sources` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  | Deprecated (DEC-0022): use knowledge_tags. Each listed source is read through its implicit tag source:<id>. |
| `user_groups.<id>.knowledge_tags` | list of string (pattern `^[a-z0-9]+(-[a-z0-9]+)*$`) |  | Knowledge tags given to the members (DEC-0022), in their own runs only. |
| `user_groups.<id>.teams` | list of string (pattern `^[a-z][a-z0-9_-]*(:[a-z][a-z0-9_-]*)?$`) |  | Teams (`payments`) or one role of a team (`payments:lead`) whose members are in this group, besides the users who list it in users.yaml. Membership only: a team run still keeps only what its team or everyone is given. |

## sources

File: `config/env/<env>/sources.yaml or sources/<id>.yaml`. Schema: [`config/schemas/sources.schema.json`](../../config/schemas/sources.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `sources` | map of object | yes |  |
| `sources.<id>.name` | string | yes |  |
| `sources.<id>.description` | string | yes |  |
| `sources.<id>.kind` | `"git"` \| `"folder"` | yes |  |
| `sources.<id>.location` | string | yes | git: the clone URL (https). folder: a path relative to the ingest root, or gs://bucket/prefix. |
| `sources.<id>.ref` | string (pattern `^[A-Za-z0-9._/-]{1,200}$`) |  | git: a branch, tag or full commit SHA (default: the default branch). |
| `sources.<id>.link` | string (pattern `^https://`) |  | Base URL of a file's page; '{path}' is replaced by the file's path, '{ref}' by the commit. |
| `sources.<id>.include` | list of string |  |  |
| `sources.<id>.exclude` | list of string |  |  |
| `sources.<id>.classification` | `"public"` \| `"internal"` \| `"confidential"` \| `"restricted"` | yes |  |
| `sources.<id>.credential` | string (pattern `^[A-Za-z0-9_-]{1,255}$`) |  | git: the Secret Manager secret holding a read token for a private repository. |
| `sources.<id>.credential_scheme` | `"basic"` \| `"bearer"` |  | git: how the read token signs in (DEC-0014): basic (default) or bearer (Bitbucket Data Center HTTP access tokens). |
| `sources.<id>.credential_username` | string (pattern `^[A-Za-z0-9._@+-]{1,100}$`) |  | git: the Basic username (default: x-token-auth for bitbucket.org, x-access-token elsewhere). |
| `sources.<id>.extract` | boolean |  | Extract concepts with Gemini (default true when the run enables extraction). |
| `sources.<id>.tags` | list of string (pattern `^[a-z0-9]+(-[a-z0-9]+)*$`) |  | Who may read this source (DEC-0022): everyone holding one of these tags. `everyone`: every user's broad context, and the context of teams that list everyone. Every source also carries its implicit tag `source:<id>`. |
| `sources.<id>.everyone` | boolean |  | Deprecated (DEC-0022): tag the source `everyone` instead. true still gives it to everyone, in broad and team context alike. |

## system

File: `config/env/<env>/system.yaml`. Schema: [`config/schemas/system.schema.json`](../../config/schemas/system.schema.json).

| Attribute | Type | Required | Description |
|---|---|---|---|
| `tool_groups` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  |  |
| `sources` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  | Deprecated (DEC-0022): use knowledge_tags. Each listed source is read through its implicit tag source:<id>. |
| `knowledge_tags` | list of string (pattern `^[a-z0-9]+(-[a-z0-9]+)*$`) |  | Knowledge tags the system identity may read (DEC-0022). `everyone` is not implied. |
| `teams` | list of string (pattern `^[a-z][a-z0-9_-]*$`) |  | The teams whose systems unattended runs may act on. |
| `machine_users` | map of string (pattern `^[A-Za-z0-9._@-]{1,100}$`) |  | Provider -> the login of the machine user whose system connection acts for unattended runs; a merge by it never approves. Optional: leave a provider out when its connection has no machine user, and the repository's branch rules decide who may merge (DEC-0029). |
| `simulation` | object |  | Simulated events until the webhooks are set up (DEC-0016). Without it, every simulation is refused. |
| `simulation.teams` | list of string (pattern `^[a-z][a-z0-9_-]*$`) | yes | The teams whose members may send simulated events from sdlc_ui; each must be one of `teams`. |

