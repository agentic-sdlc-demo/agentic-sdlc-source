# sdlc_control

A team's sdlc-control repository ([Control Repository](../../spec/components/control-repository.md);
[DEC-0012](../../spec/decisions/DEC-0012.md), [DEC-0018](../../spec/decisions/DEC-0018.md); FR-SDLC-001,
FR-SDLC-013), shared by user_agent_mcp (as the user) and event_agent_mcp (as the system identity). It knows the
layout and the rules; which repository is the team's, and whose connection reaches it, is the caller's business.

```mermaid
gitGraph
  commit id: "main"
  branch "agentic-sdlc/feature/F-20261130-x"
  commit id: "feature.md (approved in chat)"
  commit id: "design.md"
  commit id: "plan-app.md"
  commit id: "links.yaml writes"
  checkout main
  merge "agentic-sdlc/feature/F-20261130-x" id: "[agentic-sdlc] PR merged by a person"
```

- A feature lives on `agentic-sdlc/feature/<control-id>`: `features/<control-id>/feature.md`, `design.md`, one
  `plan-<repo>.md` per target repository (each committed after the user approved it in chat, the approval in its
  front matter), and `links.yaml`, the record of every write.
- When the plan is final, one pull request `[agentic-sdlc] <feature summary>` takes the branch into main; a person
  merging it approves the feature, and only a merged feature is implemented (`require_merged`). A merge by a system
  account never approves.
- Writes after the merge are recorded on the same branch, created again from main if it was deleted. No write ever
  goes to main.
- `ControlRepository.approval`, `commit_approved`, `open_feature`, `open_implementation`, `record`, `links`.

## Build and test

```sh
cd libs/sdlc_control && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: user_agent_mcp, event_agent_mcp.
