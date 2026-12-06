---
type: Component
title: Build Packaging
description: Packages each deployable component, from one commit, as a self-contained build folder laid out as it runs, for deployment in a regulated environment without direct access to the repository.
tags: [component, platform, delivery]
status: draft
x-layer: platform
x-folder: tools/
x-depends-on: [/components/configuration-registry, /components/gcp-foundation, /components/agent-runtime]
x-satisfies: [/requirements/non-functional/NFR-OPS-004]
---

# Purpose

Lets a regulated environment that cannot reach the platform's repository or Google Cloud projects receive, review,
build and deploy the platform's components. Each component becomes one folder that builds its image on its own.

# Responsibilities

- Package one, several or all deployable components from a commit into `agentic-sdlc-<commit>/`, one subfolder
  per component, refusing uncommitted changes unless told otherwise.
- Python components: copy the source of the component's package and of every library it depends on (read from
  the lock file, transitively) as plain files. Copy the files its Dockerfile ships (for example the skills or the
  knowledge store) to the paths that Dockerfile gives them. Write a launcher that calls the component's `main()`.
  - Agents: the folder is the image's `/`, with `app/` holding the source and `agent_app.py`.
  - Other components: the folder is the image's `/app`, with `main.py`.
- Write `pyproject.toml` with the third-party dependencies pinned from the lock file. The Dockerfile installs them,
  and uv at the version of the component's own build, from the index in the build argument `PYTHON_INDEX_URL`
  (PyPI by default, the environment's private index in a regulated environment).
- Write a Dockerfile made from the component's own. It keeps the base image, system packages, variables, user, port
  and health check. It replaces the workspace build stage with copying the folder and installing the dependencies,
  and starts the launcher.
- sdlc_ui: copy every file git sees in its folder, unchanged, with its own Dockerfile, whose build argument
  `NPM_CONFIG_REGISTRY` names the npm registry.
- Add the component's README to each subfolder, and the repository's README to `agentic-sdlc-<commit>/`, for
  reference only.
- Agents with a `deploy.py` (user_agent, ci_workflow_agent, operations_agent): add `agent_runtime/` to the package, left out of its
  image, with `source.tar.gz`, the source archive the agent's `deploy.py` sends, made deterministic (the same source
  gives the same bytes), and `engine.json` (entry point, Python version, class methods, commit)
  ([DEC-0028](../decisions/DEC-0028.md)).
- Copy `infra/standalone/` into every package as `terraform/`: one root module for a whole environment, with
  `shared.tf` and one file per component, each created once its image or package variable is set, so each
  component's pipeline applies its own part. It deploys the agents to Agent Runtime from their `agent_runtime/`.
  Staging the same commit again replaces the bundle's files and keeps the local ones (variables files, state,
  plans, `backend.tf`, `.terraform/`). `terraform/build_images.sh` builds the Cloud Run components' images from the
  package folders and pushes them to the environment's registry, tagged with the commit.
- On request, stage one or more target environments' configuration, each in its own folder `config/<env>/`:
  validate and compile the shared YAML and `config/env/<env>/` as `sdlc-config publish` does, stopping before
  anything is staged if any environment is missing or does not validate.
  - `config/<env>/store/` is laid out as the configuration bucket holds it: the bundle (recording the commit),
    `active.json` naming it, and the activation record, so copying `store/` to the bucket's root activates it.
  - `config/<env>/source/` holds the YAML the bundle was compiled from, for review only.
  - `config/env/<env>/` is git-ignored, so the commit does not name it; the bundle's version, a hash of its content,
    does.

# Out of scope

- Building, signing, transferring or deploying the packages: the regulated environment's own pipelines do that
  (with the package's Terraform), including copying `config/<env>/store/` to that environment's configuration
  bucket.
- The regulated environment's private package index, npm registry and container registry.

# Interfaces

- Command: `uv run python tools/stage_build.py [<component folder>... | --all] [--config-env ENV ...
  [--config-by NAME]] [--out DIR] [--allow-dirty]`. `--config-env` may be repeated; `--config-by` is who the staged
  activations name (default: git `user.name`).
- Output: `agentic-sdlc-<commit>/` under `.build/` (or `--out`), with one subfolder per component (agents with
  `agent_runtime/`), `terraform/`, `config/<env>/` for each `--config-env`, and the repository's README.
- Build arguments of the packages: `PYTHON_INDEX_URL` (Python components), `NPM_CONFIG_REGISTRY` (sdlc_ui).
- Input contract: a Python component's Dockerfile has a `FROM ... AS build` stage followed by the runtime stage, and
  its `CMD` names a console script or `python -m <package>`; packaging stops with an error otherwise.

# Depends on

- [Configuration Registry](configuration-registry.md): its compiler and bundle format, for `config/`. Otherwise it
  reads the repository (components' folders, libraries, the lock file) and calls no platform service.
- [GCP Foundation](gcp-foundation.md): the standalone Terraform follows `infra/gcp/`, its development counterpart.
- [Agent Runtime](agent-runtime.md): an agent's engine is deployed from its package's `agent_runtime/`, as the
  agent's `deploy.py` deploys it in development.

# Owns

- The package layout, the generated Dockerfile, launcher and `pyproject.toml`, the agents' `agent_runtime/`, and
  the standalone Terraform (`infra/standalone/`). The configuration bundle's
  format and activation pointer belong to the Configuration Registry.

# Requirements

- [NFR-OPS-004: Self-contained build packages for a regulated environment](../requirements/non-functional/NFR-OPS-004.md)

# Realisation

- `tools/stage_build.py` ([DEC-0025](../decisions/DEC-0025.md)). Every
  package of the eleven deployable components builds with `docker build` from its folder alone; each image starts
  its component, which then stops on its own missing configuration as the original image does.
- `infra/standalone/` ([DEC-0028](../decisions/DEC-0028.md)): `terraform validate` passes, and a plan
  from a staged package against a new project creates every component, the engines from their `agent_runtime/`.
  operations_agent's engine, event_agent_mcp's read roles and team artifacts, and the Cloud Monitoring channel and
  alert policies (behind `ops_alerts_enabled`) follow `infra/gcp/` ([DEC-0030](../decisions/DEC-0030.md)).
- ci_workflow_agent and operations_agent gained a Dockerfile, in the same form as the other components, so they are
  packaged like the rest.

# Open questions

- See [DEC-0025](../decisions/DEC-0025.md): checksums or signatures for handing packages over.
- See [DEC-0028](../decisions/DEC-0028.md): Agent Runtime's package index, and one state or one per component.
