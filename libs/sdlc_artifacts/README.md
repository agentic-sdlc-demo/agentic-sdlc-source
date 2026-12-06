# sdlc_artifacts

Team artifacts ([FR-ART-002](../../spec/requirements/functional/FR-ART-002.md),
[DEC-0030](../../spec/decisions/DEC-0030.md)): artifacts that belong to a team, under `artifacts/teams/<team>/<name>/`
of the artifact bucket, one `<NNNN>.json` and `<NNNN>.content` per version. Only the system identity writes them
(event_agent_mcp); user_agent_mcp lists and reads them for the team's members. The bucket keeps each version 30 days.

```mermaid
flowchart LR
  EM[event_agent_mcp<br/>system identity] -- save --> B[(artifacts/teams/TEAM/NAME/)]
  B -- list, read --> UM[user_agent_mcp<br/>the team's members]
```

The store works on a folder: the Cloud Storage FUSE mount of the bucket in Google Cloud, a plain folder locally and in
tests. No environment variables.

```sh
uv run pytest libs/sdlc_artifacts
```
