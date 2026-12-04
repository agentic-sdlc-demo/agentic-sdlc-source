---
type: Functional Requirement
title: "Ingest declared sources"
description: "Knowledge sources declared in configuration are ingested and kept fresh."
tags: [requirement, knowledge]
status: draft
x-area: KNOW
x-priority: must
x-implementation: built
---

# Statement

The system shall ingest every knowledge source declared in configuration, tag each record with its source and classification, and keep it in step with the source.

# Acceptance criteria

- Each source is declared with kind, location, classification and its `tags`; who may read it follows from the
  `knowledge_tags` of teams, team roles and user groups, and the tag `everyone` ([DEC-0022](../../decisions/DEC-0022.md)). Listing sources on
  teams directly is deprecated.
- No record is stored without a source ID and classification. Every record also carries its source's tags and
  the implicit tag `source:<id>`; a change of a source's tags re-stamps its records without re-embedding.
- Re-ingest processes changed content only and removes records whose content is gone.
- Ingest runs with one service identity; every record carries the `source_id` of its source, and who may read each source follows from its tags, so results are filtered by the tags on each record.
- A private `git` source on GitHub, Bitbucket Cloud or Bitbucket Data Center is read with its token signing in as
  the source declares (`credential_scheme`, `credential_username`) or as its host expects by default ([DEC-0014](../../decisions/DEC-0014.md)).

- Keeping the store in step with its sources means running the ingest job, by hand or on its schedule; it publishes
  a new store only when every source succeeded, and Knowledge Search loads it without a new image or a restart
  ([DEC-0026](../../decisions/DEC-0026.md)).

# Notes

For now the knowledge store is JSONL files in the knowledge bucket, published by the ingest job and read by Knowledge
Search ([DEC-0026](../../decisions/DEC-0026.md)); PostgreSQL is the next upgrade.
