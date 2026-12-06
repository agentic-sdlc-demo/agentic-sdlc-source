---
type: Component
title: Connectors
description: Adapters to downstream SDLC systems - source control, issue trackers, wikis, CI - that read and write as the user with the user's own connection.
tags: [component, capability]
status: draft
x-folder: libs/sdlc_connectors/
x-layer: capability
x-depends-on: [/components/secrets, /components/configuration-registry]
x-satisfies: [/requirements/functional/FR-IDN-002, /requirements/functional/FR-CONN-001, /requirements/functional/FR-CONN-002, /requirements/functional/FR-CONN-003, /requirements/functional/FR-CONN-004, /requirements/functional/FR-CONN-005, /requirements/functional/FR-KNOW-001, /requirements/non-functional/NFR-HOST-001, /requirements/non-functional/NFR-SEC-005, /requirements/functional/FR-TRIG-003, /requirements/functional/FR-SDLC-012, /requirements/functional/FR-SDLC-013]
---

# Purpose

Workflows act on real systems: read a PR, create Jira stories, update a Confluence page. Connectors
do this as the user, so the downstream system's own permissions still apply.

# Responsibilities

- One adapter per provider and edition (for example GitHub, Bitbucket, Jira, Confluence, cloud and data-center editions).
- Manage per-user connections: OAuth or personal token, linked by the user, stored in [Secrets](secrets.md), revocable by the user.
- Manage system connections for the system identity (for example an app installation), scoped as configuration declares and used by unattended runs only, with credentials from environment variables.
- Restrict outbound calls to the hosts declared for each source.
- Normalise errors (not connected, expired, forbidden by the provider) so workflows can ask the user to reconnect.
- Serve both live tool calls and the [Ingest Pipeline](ingest-pipeline.md).

# Out of scope

- Whether the user may use a connector for a given resource: the [Access Policy](access-policy.md).

# Interfaces

- Provides: provider operations behind a uniform interface; connection management API.
- Consumes: source and host declarations; user credentials from [Secrets](secrets.md).

# Depends on

- [Secrets](secrets.md)
- [Configuration Registry](configuration-registry.md)

# Owns

- Connection records (who connected what, when, status); the credentials themselves are in Secrets.

# Requirements

- [FR-IDN-002: Act as the user end to end](../requirements/functional/FR-IDN-002.md)
- [FR-CONN-001: Per-user connections](../requirements/functional/FR-CONN-001.md)
- [FR-CONN-002: Reconnect instead of fail](../requirements/functional/FR-CONN-002.md)
- [FR-CONN-003: Downstream systems](../requirements/functional/FR-CONN-003.md)
- [FR-CONN-004: System connections](../requirements/functional/FR-CONN-004.md)
- [FR-CONN-005: Secrets never pass through agents](../requirements/functional/FR-CONN-005.md)
- [FR-KNOW-001: Ingest declared sources](../requirements/functional/FR-KNOW-001.md)
- [NFR-HOST-001: Hosted on Google Cloud](../requirements/non-functional/NFR-HOST-001.md)
- [NFR-SEC-005: Outbound host allowlist](../requirements/non-functional/NFR-SEC-005.md)
- [FR-TRIG-003: Results of unattended runs go back to the systems involved](../requirements/functional/FR-TRIG-003.md)
- [FR-SDLC-012: Jira tasks from findings](../requirements/functional/FR-SDLC-012.md)
- [FR-SDLC-013: Team control repository](../requirements/functional/FR-SDLC-013.md)

# Realisation

- Required: GitHub, Bitbucket, Jira and Confluence, each in its cloud and Data Center editions (eight adapters
  behind one interface per kind of system). First phase: Jira, GitHub and Bitbucket in both editions;
  Confluence follows later.
- Every adapter supports user connections (user_agent, with the user's own token) and system connections (the
  event-based agents, with tokens from Secret Manager); the edition decides the sign-in (OAuth or API token in
  the cloud, personal access tokens in Data Center) and the webhook format the event gateway verifies.
- Built (phase 4a): library `libs/sdlc_connectors` with Jira (Cloud: REST v3, account email and API token; Data
  Center: REST v2, personal access token), GitHub (github.com and Enterprise Server) and Bitbucket (Cloud and
  Data Center) behind one repository interface: read files and folders, open a pull request that adds files on a
  new branch; for control repositories, the last change to a file on a branch with the pull request it was merged
  through and who merged it, and a direct commit of one file. Jira also reads an issue's web links. Errors carry a
  code and the status, never the credential, the request or a response body. Checked
  against faked APIs; the cloud editions of Jira and GitHub are checked on real systems at phase 4a's exit gate.
- Branches: list by prefix and create from another branch (GitHub, Bitbucket Cloud and Data Center); Jira: open
  issues and the story points field by name.
- For unattended runs ([DEC-0015](../decisions/DEC-0015.md)): a pull request from an existing branch and a comment on
  a pull request in every edition, and the clone URL of a repository. Bitbucket Cloud now starts a pull request's
  new branch from its base (a feature branch), not the main branch. `sdlc_connectors.testing` holds an in-memory
  GitHub for the tests of the components that use the connectors.
- For reviews ([DEC-0018](../decisions/DEC-0018.md)): GitHub lists a pull request's changed files with their
  patches (cut to 20,000 characters each), the check runs of a commit, and posts a pull request review with inline
  comments, always with event `COMMENT`; the pull request facts carry its head commit and title. Jira updates an
  issue's summary and description. Bitbucket answers `not_supported` for these for now.
- [DEC-0021](../decisions/DEC-0021.md): GitHub's open pull requests carry their head commit.
- Phase 6 ([DEC-0030](../decisions/DEC-0030.md)): Jira finds a project's issues by label and comments on an issue; GitHub resolves a commit from a
  prefix, lists the merged pull requests that brought it and comments on it.
