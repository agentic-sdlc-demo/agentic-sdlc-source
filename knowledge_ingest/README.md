# knowledge_ingest

Ingests the knowledge sources declared in the active configuration into the JSONL knowledge store
([Ingest Pipeline](../spec/components/ingest-pipeline.md); FR-KNOW-001, FR-KNOW-003,
[DEC-0011](../spec/decisions/DEC-0011.md)). It runs as a step of a Cloud Build pipeline, before the Knowledge
Search image is built from its output; it is not a service.

## Architecture

```mermaid
flowchart LR
  CFG[(Active bundle<br/>sources)] --> I
  subgraph Build["Cloud Build (knowledge_ingest SA)"]
    P[(Previous store<br/>knowledge bucket)] --> I[sdlc-knowledge-ingest]
    I --> N[New store<br/>chunks, entities, edges,<br/>manifest, extractions]
    N --> IMG[docker build<br/>knowledge-search:TAG]
    IMG --> RO[gcloud run deploy<br/>knowledge-search]
  end
  G[git sources<br/>read tokens: Secret Manager] --> I
  F[folder sources<br/>build checkout or gs://] --> I
  I -. embeddings, extraction .-> V[(Vertex AI)]
  N --> KB[(Knowledge bucket)]
```

- Sources come from the active bundle. A `folder` source is read under `--root` (default: the current folder, the
  build checkout) or from a `gs://` prefix; a `git` source is shallow-cloned at its `ref` with its `credential`.
- The previous store (`--previous`, default `--out`) supplies unchanged files' chunks, embeddings and extractions,
  so a refresh embeds and extracts only what changed. `--source ID` re-reads only those sources.
- Every record carries its `source_id` and `classification`. `manifest.json` records the run and each source's
  status; the run exits 1 when a source failed, and that source keeps its previous records.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `CONFIG_SOURCE` | - | Published bundles (or `--config`): a folder or `gs://<configuration bucket>` |
| `SDLC_ENV` | `local` | The environment whose active bundle is read (or `--env`) |
| `KNOWLEDGE_PATH` | `.data/knowledge` | Output folder (or `--out`) |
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
# With Vertex AI (your Application Default Credentials)
GOOGLE_CLOUD_PROJECT=<project> uv run sdlc-knowledge-ingest --env dev --config gs://<config bucket> \
    --out knowledge_search/knowledge
```

## Deploy to Google Cloud (a refresh)

A refresh is one Cloud Build run of [cloudbuild.yaml](cloudbuild.yaml) as the knowledge_ingest service account: it
fetches the previous store from the knowledge bucket, ingests, keeps the new store, builds and pushes the
knowledge-search image, and rolls `knowledge-search` out to it. From the repository root (you must be in
`knowledge_refreshers`):

```sh
gcloud builds submit --config knowledge_ingest/cloudbuild.yaml --region europe-west3 \
  --service-account projects/<project>/serviceAccounts/<knowledge_ingest_service_account> \
  --gcs-source-staging-dir gs://<knowledge_bucket>/source \
  --substitutions _CONFIG_BUCKET=<config_bucket>,_KNOWLEDGE_BUCKET=<knowledge_bucket> .
```

The values are Terraform outputs (`knowledge_ingest_service_account`, `knowledge_bucket`, `config_bucket`). The
upload skips what `.gitignore` lists; folder sources such as `spec/` are read from it. A failed source stops the
build before anything is kept or rolled out.
