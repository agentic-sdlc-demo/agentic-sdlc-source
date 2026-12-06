---
type: Component
title: Skill Library
description: Versioned instruction packages that teach an agent step how to do one SDLC task, global or team-specific.
tags: [component, capability, agent]
status: draft
x-layer: capability
x-folder: skills/
x-depends-on: [/components/configuration-registry]
x-satisfies: [/requirements/functional/FR-AUTHZ-002, /requirements/functional/FR-WFL-006, /requirements/functional/FR-AGT-001, /requirements/functional/FR-SKILL-001, /requirements/non-functional/NFR-HOST-001, /requirements/functional/FR-SDLC-004]
---

# Purpose

Skills carry the know-how (how this organisation writes a user story, what a design review checks),
separate from workflow structure and from access rules.

# Responsibilities

- Store skills as content packages (instructions, templates, examples, reference files) with a globally unique name.
- Support global skills and team add-ons that extend or override them for a team.
- Version skills so a run uses exactly the skill versions its workflow version pinned.
- Serve a skill only to a caller whose effective policy includes it.

# Out of scope

- Access rules for skills, declared in configuration and decided by the [Access Policy](access-policy.md).
- Workflow structure: the [Workflow Catalog](workflow-catalog.md).

# Interfaces

- Provides: `get(skill, version)`, `list(identity, team?)`.
- Consumes: skill content published in the [Configuration Registry](configuration-registry.md) bundle.

# Depends on

- [Configuration Registry](configuration-registry.md)

# Owns

- Skill content and version history.

# Requirements

- [FR-AUTHZ-002: Selective disclosure](../requirements/functional/FR-AUTHZ-002.md)
- [FR-WFL-006: Reproducible runs](../requirements/functional/FR-WFL-006.md)
- [FR-AGT-001: Bounded agent steps](../requirements/functional/FR-AGT-001.md)
- [FR-SKILL-001: Skill packages](../requirements/functional/FR-SKILL-001.md)
- [NFR-HOST-001: Hosted on Google Cloud](../requirements/non-functional/NFR-HOST-001.md)
- [FR-SDLC-004: Fresh-context document review](../requirements/functional/FR-SDLC-004.md)

# Realisation

- Skills are packaged in the latest stable SKILL.md format, in folder `skills/`.
- Built (phase 4a): stage skills `brainstorm`, `features-and-stories` and `design-specification`, and seven
  reviewers (structure, writing style, clarity for a new reader, design decisions, readiness to build, technical
  detail, unnecessary complexity) adapted from the Elephant-Goldfish Model's Goldfish reviewers (Apache-2.0,
  attributed in `skills/NOTICE`). Every reviewer returns findings as JSON with a severity, a location, the problem
  and a suggested change. user_agent's tests load each skill with ADK's skill loader.
- `implementation-plan` and `implementation` ([DEC-0015](../decisions/DEC-0015.md)): ci_workflow_agent's plan per
  target repository and implementation through the Code Workspace.
- `review-security-code` and `review-quality-code` ([DEC-0018](../decisions/DEC-0018.md)): ci_workflow_agent's
  reviewers of one pull request (or a plan), returning a summary and findings with a severity (`blocker`, `major`,
  `minor`, `info`), a `path:line` location, evidence and a fix; CI results are evidence, not repeated. The
  `implementation-plan` skill is now used by user_agent only.
- [DEC-0021](../decisions/DEC-0021.md): the `implementation` skill addresses review findings on a
  revision, as data checked against the code, and reports each by its ID.
- [DEC-0027](../decisions/DEC-0027.md): the `implementation` skill never writes a lockfile the brief lists; the
  repository's lock step regenerates it. It stops for a lockfile only where the repository declares no lock step.
- Operations ([DEC-0030](../decisions/DEC-0030.md)): operations_agent's `ops-alert-triage`, `ops-alert-closed`,
  `ops-deployment-check`, `ops-deployment-failed` and `ops-job-failure`. Each reads the brief its workflow gathered
  (metrics, logs, revisions or executions of the one declared service or job), may read more with the `ops_read` tools
  within a budget, and ends with the JSON its workflow checks: a diagnosis (kind, title, summary, impact, evidence,
  suspected change, reproduction, links), a closing summary, or a deployment's outcome (`healthy`, `degraded`,
  `failed`).
- `knowledge-lookup` ([DEC-0022](../decisions/DEC-0022.md)): global, not extendable by teams; how to search, explore the graph, read past a
  chunk and cite. Its frontmatter lists its tools (`metadata.adk_additional_tools`: `knowledge_search`,
  `knowledge_graph`, `knowledge_read`, `knowledge_sources`), which ADK's `SkillToolset` makes available once the
  skill is loaded. The stage skills point to it instead of naming tools; `design-specification` adds a
  `Knowledge tags` row to the design's header.
