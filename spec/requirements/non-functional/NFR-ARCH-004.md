---
type: Non-Functional Requirement
title: "Knowledge backend isolated"
description: "Knowledge ingestion and search run as their own services; the MCP server only proxies to them."
tags: [requirement, architecture]
status: draft
x-area: ARCH
x-priority: must
x-implementation: built
---

# Statement

The system shall run knowledge ingestion and knowledge search as services of their own, separate from the MCP
server, which only proxies knowledge requests to the search service.

# Acceptance criteria

- The MCP server holds no credentials for the knowledge store and runs no knowledge queries itself.
- The MCP server keeps the user's token. It sends each proxied request with a filter attribute (the readable
  knowledge tags, and later a classification ceiling) that it computed from the verified caller's grants
  ([DEC-0022](../../decisions/DEC-0022.md)).
- The search service (knowledge_mcp, an MCP server) accepts calls only from the MCP servers' service accounts,
  refuses a query without a filter attribute, and applies the filter before any result is ranked or returned.
  It reads no configuration, users or teams: it filters plainly by the tags stamped on its records, so ingest
  and search can be replaced by another engine that does the same.
- Ingestion and search are deployed, scaled and released independently of the MCP server.
