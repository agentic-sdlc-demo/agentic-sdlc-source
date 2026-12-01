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

# Notes

For now the knowledge store is JSONL files built into the knowledge search image, so keeping it in step with a source means re-running ingest and deploying a new image.
