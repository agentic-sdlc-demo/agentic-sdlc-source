# sdlc_connectors

Adapters for downstream systems ([Connectors](../../spec/components/connectors.md); FR-CONN-001): Jira, GitHub and
Bitbucket, each in its cloud and Data Center edition. Callers pass a connection's credential (the user's own, or a
machine user's); adapters keep nothing and never put the credential, a request or a response body in an error.

```mermaid
flowchart LR
  C["Caller + Credential"] --> R["repository(system, edition, base_url, repo, credential)"]
  R --> GH[GitHub<br/>cloud, Enterprise Server]
  R --> BC[BitbucketCloud]
  R --> BD[BitbucketDataCenter]
  C --> J["Jira(base_url, edition, credential)"]
  GH & BC & BD & J --> E[ConnectorError: code + safe message]
```

| Module | What it offers |
|---|---|
| `repos` | `Repository` protocol: read files and folders, branches, commits, pull requests (open, facts, files, checks, reviews, comments); `clone_url`, `git_authorization` |
| `jira` | Issues: get, search, create (features, stories, tasks), update, link, web links; ADF ↔ text |
| `base` | `Credential`, `ConnectorError`, the HTTP client |
| `testing` | `FakeGitHub` and friends, for other components' tests |

Bitbucket answers `not_supported` for the review operations for now.

## Build and test

```sh
cd libs/sdlc_connectors && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: user_agent_mcp, event_agent_mcp, event_gateway, code_workspace, sdlc_control.
