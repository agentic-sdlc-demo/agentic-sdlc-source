---
type: Component
title: Ingest Pipeline
description: Reads declared knowledge sources, chunks, embeds and extracts a knowledge graph, tagging every record with its source and classification.
tags: [component, knowledge]
status: draft
x-layer: knowledge
x-folder: knowledge_ingest/
x-depends-on: [/components/configuration-registry, /components/connectors, /components/knowledge-store, /components/observability]
x-satisfies: [/requirements/functional/FR-KNOW-001, /requirements/functional/FR-KNOW-003, /requirements/non-functional/NFR-HOST-001, /requirements/non-functional/NFR-ARCH-002, /requirements/non-functional/NFR-ARCH-003, /requirements/non-functional/NFR-ARCH-004, /requirements/non-functional/NFR-OPS-002]
---

# Purpose

Gives workflows a grounded view of a team's systems: code, designs, tickets, documentation.

# Responsibilities

- Ingest each source declared in configuration (repositories at a pinned commit or tracked branch, buckets, wikis, issue trackers) on schedule or on change.
- Chunk, embed (on Vertex AI) and extract entities and relations into the [Knowledge Store](knowledge-store.md).
- Tag every record with its source ID and classification; never write untagged data.
- Ingest incrementally and remove records whose source content is gone.
- Report each ingest run's status per source.

# Out of scope

- Serving queries: the [Knowledge Store](knowledge-store.md).

# Interfaces

- Provides: ingest jobs, per-source status.
- Consumes: source declarations, connector reads, embeddings.

# Depends on

- [Configuration Registry](configuration-registry.md)
- [Connectors](connectors.md)
- [Knowledge Store](knowledge-store.md)
- [Observability](observability.md)

# Owns

- Ingest run history and per-source checkpoints.

# Requirements

- [FR-KNOW-001: Ingest declared sources](../requirements/functional/FR-KNOW-001.md)
- [FR-KNOW-003: Ingest status](../requirements/functional/FR-KNOW-003.md)
- [NFR-HOST-001: Hosted on Google Cloud](../requirements/non-functional/NFR-HOST-001.md)
- [NFR-ARCH-002: Hostnames and service URLs are configuration](../requirements/non-functional/NFR-ARCH-002.md)
- [NFR-ARCH-003: Self-contained components](../requirements/non-functional/NFR-ARCH-003.md)
- [NFR-ARCH-004: Knowledge backend isolated](../requirements/non-functional/NFR-ARCH-004.md)
- [NFR-OPS-002: Local Docker Compose environment](../requirements/non-functional/NFR-OPS-002.md)

# Realisation

- Folder `knowledge_ingest/`, self-contained, separate from the MCP servers and from Knowledge Search; the only
  writer of the Knowledge Store. In Google Cloud it runs as the Cloud Run job `<prefix>-knowledge-ingest`
  ([DEC-0026](../decisions/DEC-0026.md), **proposed**, built ahead of acceptance), by hand or on its Cloud Scheduler
  schedule (nightly by default): with `KNOWLEDGE_STORE` (or `--publish`) it starts from the store the knowledge
  bucket's `current.json` names, writes the new store to a temporary folder and publishes it (`stores/<id>/`, then
  `current.json`) only when every source succeeded; a failed run publishes nothing. Locally it writes a folder
  (`--out`).
- Built ([DEC-0011](../decisions/DEC-0011.md)): `sdlc-knowledge-ingest` reads the sources of the
  active configuration bundle. A `git` source is shallow-cloned at its ref, with a read token from Secret
  Manager passed in an HTTP header through git's environment for a private repository (Basic with the host's
  username, `x-token-auth` for bitbucket.org and `x-access-token` elsewhere, or the declared `credential_username`;
  or Bearer with `credential_scheme: bearer`, [DEC-0014](../decisions/DEC-0014.md)); a `folder` source is a
  path under `--root` (locally) or a `gs://` prefix (the job has no repository checkout). Text files only, filtered by include and exclude patterns.
- Chunks: Markdown by heading, other files by 60-line windows; embedded with `gemini-embedding-001` (768
  dimensions, europe-west3). Graph: the source, files (described by their title), Markdown sections, Python
  classes and functions, with `contains`, `links_to` and `imports` edges; and concepts with their relations,
  extracted per file by `gemini-3.8-flash` (in `eu`, where it is served), linked by `mentions`.
- Tags ([DEC-0022](../decisions/DEC-0022.md)): every chunk, entity and edge carries its source's current tags (the
  declared `tags` and `source:<id>`), as does each source's manifest entry. Tags are stamped on every run, on
  reused and carried records too, so a change of a source's tags needs no re-embedding.
- Incremental: an unchanged file keeps its chunks, embeddings and cached extraction from the previous store; a
  file that is gone is left out. A source that cannot be read keeps its previous records and is reported as
  failed, and the run exits 1. `manifest.json` records the run and each source's status
  ([FR-KNOW-003](../requirements/functional/FR-KNOW-003.md)).
- Runs with one service identity, a dedicated service account, for every source. Every record carries the `source_id` of its source; the teams that may read a source are declared in configuration, and Knowledge Search filters on `source_id` ([FR-AUTHZ-004](../requirements/functional/FR-AUTHZ-004.md)).
