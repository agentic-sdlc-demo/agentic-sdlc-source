---
type: Non-Functional Requirement
title: "Self-contained build packages for a regulated environment"
description: "Each deployable component can be packaged, all of a commit in one agentic-sdlc-<commit> folder, as a folder that builds its container image on its own, without the repository, so it can be handed over, reviewed, built and deployed in a regulated environment that has no direct access to the platform's repository or Google Cloud projects."
tags: [requirement, operability]
status: draft
x-area: OPS
x-priority: must
x-implementation: built
---

# Statement

The system shall package each deployable component as a self-contained build folder, made from one commit, that
builds the component's container image with no access to the platform's repository or Google Cloud projects, so
the component can be packaged and deployed in a regulated environment without direct access.

# Acceptance criteria

- One command packages one, several or all deployable components from a commit into one folder,
  `agentic-sdlc-<commit>/`, with one subfolder per component.
- A package builds with `docker build` from its own folder alone. It needs no uv workspace, no other component's
  folder and no file outside the package.
- Code ships as plain source files, not built packages (no wheels). The package is laid out exactly as the code
  runs in the image, so it can be reviewed as it will run:
  - agents (interactive and event-based): the package is the image's `/`, holding `app/` (the source, the files
    the component ships, and the launcher `agent_app.py`) and `pyproject.toml`;
  - every other Python component: the package is the image's `/app`, holding the source, the files the component
    ships, the launcher `main.py` and `pyproject.toml`;
  - sdlc_ui, which already builds from its own folder, is copied as it is.
- The launcher calls the component's `main()`. Code runs from `/app`, the same paths as the component's own image,
  so no path or variable in the image changes.
- Third-party dependencies are pinned to the versions in the repository's lock file and listed in the package's
  `pyproject.toml`; that is the only thing installed. They come from the Python package index given as a build
  argument (`PYTHON_INDEX_URL`, by default PyPI), such as the environment's private index; so does the build tool
  (uv). sdlc_ui's npm registry is a build argument too (`NPM_CONFIG_REGISTRY`, by default npmjs).
- The package's Dockerfile only copies the folder, installs the dependencies, sets the component's variables and
  starts the launcher. Base image, system packages, user, port and health check are those of the component's own
  Dockerfile.
- Each package carries the component's README, and `agentic-sdlc-<commit>/` the repository's README, for reference;
  neither goes into an image.
- Git-ignored local output (dependency folders, build output) and files the repository's `.dockerignore` excludes
  stay out of a package.

# Notes

Decided in [DEC-0025](../../decisions/DEC-0025.md) (**proposed**, built ahead of acceptance). Related:
[NFR-ARCH-003](NFR-ARCH-003.md) (each component builds and tests on its own in the repository) and
[NFR-OPS-001](NFR-OPS-001.md) (reproducible images): an image built from a package is built in the regulated
environment, from the same commit, not promoted from the development project.

The regulated environment has a private Python package index and npm registry through which every public package
is available, and runs the agents on Agent Runtime, as development does. The base images come from its own
container registry.
