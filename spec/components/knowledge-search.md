---
type: Component
title: "Knowledge Search"
description: "A separately hosted search service over the knowledge graph backend: semantic, keyword, hybrid and graph queries, filtered by the data-scope attribute the MCP server sends."
tags: [component, knowledge]
status: draft
x-layer: knowledge
x-folder: knowledge_search/
x-depends-on: [/components/knowledge-store, /components/observability]
x-satisfies: [/requirements/functional/FR-AUTHZ-004, /requirements/functional/FR-KNOW-002, /requirements/non-functional/NFR-HOST-001, /requirements/non-functional/NFR-ARCH-002, /requirements/non-functional/NFR-ARCH-003, /requirements/non-functional/NFR-ARCH-004, /requirements/non-functional/NFR-OPS-002, /requirements/functional/FR-AGT-005, /requirements/functional/FR-KNOW-004]
---

# Purpose

The read side of the knowledge backend, isolated from the MCP servers ([NFR-ARCH-004](../requirements/non-functional/NFR-ARCH-004.md)): knowledge_mcp, an MCP server that only the MCP servers call. They relay agents' knowledge requests here with the readable knowledge tags as the filter attribute; the user's token stays with the MCP server. It knows no configuration, users or teams, so it can be replaced by any engine that filters by tags ([DEC-0022](../decisions/DEC-0022.md)).

# Responsibilities

- Accept calls only from the MCP servers' service accounts (Cloud Run invoker IAM and a Google-signed ID token
  with this service as audience).
- Require a filter attribute on every call: the readable knowledge tags that the MCP server computed for the
  caller (later, a classification ceiling too). Refuse a call without one.
- Answer vector, keyword, hybrid and graph queries against the [Knowledge Store](knowledge-store.md), embedding
  queries on Vertex AI, with the filter applied before any result is ranked or returned.
- Return results with their source ID and a link or path to the original.

# Out of scope

- Writing knowledge: the [Ingest Pipeline](ingest-pipeline.md).
- Deciding what a caller may read: the MCP servers, through the [Access Policy](access-policy.md).
- Verifying user tokens: the MCP servers.

# Interfaces

- Provides: an MCP server at `/mcp` with `knowledge_search`, `knowledge_graph`, `knowledge_read` and
  `knowledge_sources`, each with `filter.tags`, for user_agent_mcp (and event_agent_mcp later).
- Consumes: the knowledge store, embeddings; URLs from environment variables.

# Depends on

- [Knowledge Store](knowledge-store.md)
- [Observability](observability.md)

# Owns

- Nothing durable.

# Requirements

- [FR-AUTHZ-004: Data scope](../requirements/functional/FR-AUTHZ-004.md)
- [FR-KNOW-002: Knowledge search](../requirements/functional/FR-KNOW-002.md)
- [NFR-HOST-001: Hosted on Google Cloud](../requirements/non-functional/NFR-HOST-001.md)
- [NFR-ARCH-002: Hostnames and service URLs are configuration](../requirements/non-functional/NFR-ARCH-002.md)
- [NFR-ARCH-003: Self-contained components](../requirements/non-functional/NFR-ARCH-003.md)
- [NFR-ARCH-004: Knowledge backend isolated](../requirements/non-functional/NFR-ARCH-004.md)
- [NFR-OPS-002: Local Docker Compose environment](../requirements/non-functional/NFR-OPS-002.md)
- [FR-AGT-005: Ad-hoc knowledge search and brainstorm chat](../requirements/functional/FR-AGT-005.md)
- [FR-KNOW-004: Knowledge scope: broad in chat, team in workflows](../requirements/functional/FR-KNOW-004.md)

# Realisation

- The image holds no knowledge ([DEC-0026](../decisions/DEC-0026.md), **proposed**, built ahead of acceptance): in
  Google Cloud the service reads the knowledge bucket (`KNOWLEDGE_STORE`) with its own account, loads the store
  `current.json` names at start-up (before the first publish it finds nothing) and checks `current.json` every
  `KNOWLEDGE_REFRESH_SECONDS` (300); a new store is loaded beside the one in use and then replaces it, with no
  restart, and a failed check keeps the one in use. Locally it reads the folder `KNOWLEDGE_PATH` once
  ([Knowledge Store](knowledge-store.md)). It writes nothing.
- Folder `knowledge_search/`, self-contained; a Cloud Run service in europe-west3 with internal-only ingress,
  reached by the two MCP servers through their VPC egress, with Cloud Run invoker granted to their service
  accounts alone.
- Built ([DEC-0011](../decisions/DEC-0011.md), [DEC-0022](../decisions/DEC-0022.md)): knowledge_mcp at `/mcp`
  (stateless Streamable HTTP, JSON responses). `knowledge_search` (vector, keyword and hybrid by reciprocal rank
  fusion); `knowledge_graph` (an entity's neighbourhood, at most two hops, found by the words of a name in any order,
  ignoring case and separators, or by an entity ID, a search result's ID or a file path; an empty answer carries a
  `hint` with visible names sharing a word); `knowledge_read` (a file's text, or the section around a hit, overlapping
  code windows once, at most 50,000 characters); `knowledge_sources` (the visible sources with tags and last
  ingest). Each needs `filter.tags`; a record is visible when it carries one of them (a record written before tags
  carries its own `source:<id>`); the store is narrowed to visible records before anything is scored, keyword
  statistics included, and graph traversal never visits an invisible node or edge. Results carry their tags.
- Deployed to development as `knowledge-search` with internal ingress; its image is built and deployed like any
  other service's, and new knowledge reaches it through the bucket.
- Callers: a Google ID token with this service's URL as audience, from an account in `ALLOWED_CALLERS`;
  `CALLER_AUTH=none` only in the local environment. Vector queries are refused when the store's embedding model
  differs from the service's. Query text is never logged.
