# knowledge_ingest

Ingests the knowledge sources declared in the active configuration into the JSONL knowledge store
([Ingest Pipeline](../spec/components/ingest-pipeline.md); FR-KNOW-001, FR-KNOW-003,
[DEC-0011](../spec/decisions/DEC-0011.md)). In Google Cloud it runs as the Cloud Run job
`sdlc-dev-knowledge-ingest`, by hand or on its schedule, and publishes each new store to the knowledge bucket,
where Knowledge Search picks it up ([DEC-0026](../spec/decisions/DEC-0026.md), proposed). It is not a service.

## Architecture

```mermaid
flowchart LR
  CFG[(Active bundle<br/>config bucket)] --> I
  SCH[Cloud Scheduler<br/>or gcloud run jobs execute] --> JOB
  subgraph JOB["Cloud Run job (knowledge_ingest SA)"]
    P[Previous store<br/>the one current.json names] --> I[sdlc-knowledge-ingest]
    I --> N[New store, in /tmp<br/>chunks, entities, edges,<br/>manifest, extractions]
  end
  G[git sources<br/>read tokens: Secret Manager] --> I
  F[folder sources<br/>gs://] --> I
  I -. embeddings, extraction .-> V[(Vertex AI)]
  KB[(Knowledge bucket<br/>stores/ID/, current.json)] --> P
  N -- "all sources succeeded:<br/>stores/ID/, then current.json" --> KB
  KB --> KS[Knowledge Search<br/>reloads within 5 min]
```

- Sources come from the active bundle. A `folder` source is read under `--root` (default: the current folder;
  locally only, the job has no repository checkout) or from a `gs://` prefix; a `git` source is shallow-cloned at
  its `ref` with its `credential`.
- The previous store supplies unchanged files' chunks, embeddings and extractions, so a refresh embeds and extracts
  only what changed. With `--publish` (or `KNOWLEDGE_STORE`), as the job runs, it is the published current store;
  otherwise `--previous`, default `--out`. `--source ID` re-reads only those sources.
- Every record carries its `source_id` and `classification`. `manifest.json` records the run and each source's
  status; the run exits 1 when a source failed, and that source keeps its previous records. A run with
  `--publish` publishes only when every source succeeded, so a failed run changes nothing that is served.
- Publishing (`sdlc_knowledge.published`) uploads the store as `stores/<id>/`, the manifest last, then rewrites
  `current.json`, and keeps the newest three stores.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `CONFIG_SOURCE` | - | Published bundles (or `--config`): a folder or `gs://<configuration bucket>` |
| `SDLC_ENV` | `local` | The environment whose active bundle is read (or `--env`) |
| `KNOWLEDGE_PATH` | `.data/knowledge` | Output folder (or `--out`), without `KNOWLEDGE_STORE` |
| `KNOWLEDGE_STORE` | - | Publish here (or `--publish`): `gs://<knowledge bucket>` (the job), or a folder |
| `EMBEDDINGS` | `vertex` | `vertex`, or `hash` for local runs and tests |
| `GOOGLE_CLOUD_PROJECT` | - | Vertex AI and Secret Manager |
| `VERTEX_LOCATION` | `europe-west3` | Embedding region |
| `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS` | `gemini-embedding-001`, `768` | Must match knowledge_search |
| `EXTRACTION` | `vertex` | Anything else turns concept extraction off (as `--no-extract`) |
| `EXTRACT_MODEL`, `EXTRACT_LOCATION` | `gemini-3.8-flash`, `eu` | Concept extraction; the model has no europe-west3 endpoint |
| `INGEST_SECRET_<NAME>` | - | Locally only: a source's read token instead of Secret Manager secret `<name>` |
| `LOG_LEVEL` | `INFO` | Minimum log level |

Sources and who may read them: `config/env/<env>/sources/` ([samples](../docs/configuration/samples.md)).

## Build and test

```sh
cd knowledge_ingest && uv run pytest
```

## Run locally

```sh
# The hash embedder, no Google Cloud access
EMBEDDINGS=hash uv run sdlc-knowledge-ingest --env local --config .data/config --out .data/knowledge --no-extract
# With Vertex AI (your Application Default Credentials), into a local folder
GOOGLE_CLOUD_PROJECT=<project> uv run sdlc-knowledge-ingest --env dev --config gs://<config bucket> \
    --out .data/knowledge
```

## Deploy to Google Cloud

Terraform: [infra/gcp/knowledge.tf](../infra/gcp/knowledge.tf). Build and push the image, set
`knowledge_ingest_image` in the tfvars, plan and apply; that creates the job `sdlc-dev-knowledge-ingest` and its
schedule (`knowledge_refresh_schedule`, nightly at 03:00 Europe/Berlin by default; empty for by hand only).

```sh
docker build -f knowledge_ingest/Dockerfile -t $REPO/knowledge-ingest:$TAG . && docker push $REPO/knowledge-ingest:$TAG
```

## A refresh

Members of `knowledge_refreshers` start one by hand; the job runs `sdlc-knowledge-ingest` with the environment
above, publishing to the knowledge bucket:

```sh
gcloud run jobs execute sdlc-dev-knowledge-ingest --region europe-west3 --wait
gcloud run jobs executions list --job sdlc-dev-knowledge-ingest --region europe-west3 --limit 5
gcloud storage cat gs://<knowledge bucket>/current.json      # the store in use
```

Knowledge Search loads the new store within `KNOWLEDGE_REFRESH_SECONDS` (300). A failed execution publishes
nothing; its logs name the failed sources.
