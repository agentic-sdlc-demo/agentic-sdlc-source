---
type: Functional Requirement
title: "Knowledge search"
description: "Agents search knowledge by meaning, keyword and graph through the MCP server, which proxies to the knowledge search service."
tags: [requirement, knowledge]
status: draft
x-area: KNOW
x-priority: must
x-implementation: built
---

# Statement

The system shall answer semantic, keyword, hybrid and graph queries over ingested knowledge from a separately
hosted knowledge search service, reached through the MCP server, citing the source location of each result.

# Acceptance criteria

- Every result carries its source ID and a link or path to the original.
- Results are scoped per [FR-AUTHZ-004](FR-AUTHZ-004.md), by the search service.
- The MCP server proxies the request with a filter attribute that carries the caller's data scope, the readable
  tags; the user's token stays with the MCP server ([NFR-ARCH-004](../non-functional/NFR-ARCH-004.md)).
- The knowledge tools are `knowledge_search`, `knowledge_graph`, `knowledge_read` and `knowledge_sources`,
  served by knowledge_mcp behind the MCP server; results carry their tags, narrowed to the caller's ([DEC-0022](../../decisions/DEC-0022.md)).
- The graph is found by the words of a name (in any order, ignoring case and separators), by an entity ID, by a
  search result's ID or by a path; an empty answer carries a hint with similar names from visible records only.
- The knowledge-lookup skill (global, not extendable by teams) says how to choose a mode, look up the graph, read
  past a chunk and cite; it brings the four tools. Chat and workflow steps load it on demand ([DEC-0023](../../decisions/DEC-0023.md)).
