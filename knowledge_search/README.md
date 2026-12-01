# knowledge_search

Hybrid, vector, keyword and graph search over the JSONL knowledge store, filtered by the caller's data scope
([Knowledge Search](../spec/components/knowledge-search.md); FR-KNOW-002, FR-AUTHZ-004, NFR-ARCH-004,
[DEC-0011](../spec/decisions/DEC-0011.md)). Internal-only Cloud Run service; only the MCP servers call it.

## Architecture

```mermaid
flowchart LR
  M[user_agent_mcp] -- "ID token<br/>filter.sources = what the user may read" --> KS
  subgraph KS[knowledge_search]
    A[Caller check<br/>ALLOWED_CALLERS] --> F[Filter by source IDs]
    F --> H[Hybrid: embeddings + keywords]
    F --> G[Graph: entities, edges]
  end
  ST[(Store in the image<br/>chunks, entities, edges,<br/>manifest)] -.-> F
  H -. query embedding .-> V[(Vertex AI)]
```

The MCP server computes the sources a user (or team run) may read from the configuration; this service answers from
those sources alone and never decides access itself.

| Endpoint | Body | Returns |
|---|---|---|
| `POST /search` | `{query, mode: hybrid\|vector\|keyword, limit, filter: {sources: [...]}}` | Chunks with source, link, lines and heading |
| `POST /graph` | `{entity \| name, depth: 1\|2, limit, filter}` | An entity's neighbourhood |
| `POST /status` | `{filter}` | The ingest run behind this image, for those sources |
| `GET /healthz` | - | Health |

A query without `filter.sources` is 400 `filter_required`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8083` | Port (Cloud Run sets it) |
| `KNOWLEDGE_PATH` | `/app/knowledge` | The store's folder |
| `PUBLIC_URL` | `http://localhost:$PORT` | Audience of callers' ID tokens |
| `ALLOWED_CALLERS` | required with `id_token` | Comma-separated service accounts of the MCP servers |
| `CALLER_AUTH` | `id_token` | `none` skips the check, locally only |
| `SDLC_ENV` | `local` | Environment |
| `EMBEDDINGS` | `vertex` | `vertex` or `hash`; must match the store |
| `GOOGLE_CLOUD_PROJECT`, `VERTEX_LOCATION` | -, `europe-west3` | Query embeddings |
| `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS` | `gemini-embedding-001`, `768` | Must match the store |
| `LOG_LEVEL` | `INFO` | Minimum log level |

## Build and test

```sh
cd knowledge_search && uv run pytest
```

The image includes the store from `knowledge_search/knowledge/` (git-ignored), which
[knowledge_ingest](../knowledge_ingest/README.md) writes just before the build.

## Run locally

```sh
EMBEDDINGS=hash uv run sdlc-knowledge-ingest --env local --config .data/config --out .data/knowledge --no-extract
docker compose --env-file compose/local.env up --build knowledge-search        # mounts .data/knowledge
# or: KNOWLEDGE_PATH=.data/knowledge CALLER_AUTH=none EMBEDDINGS=hash uv run sdlc-knowledge-search
curl -X POST localhost:8083/search -H 'content-type: application/json' \
  -d '{"query":"event gateway","mode":"hybrid","limit":5,"filter":{"sources":["platform-spec"]}}'
```

## Deploy to Google Cloud

Terraform: [infra/gcp/knowledge.tf](../infra/gcp/knowledge.tf). Internal ingress; runs as
`sdlc-dev-knowledge-search`; `ALLOWED_CALLERS` is the MCP servers' accounts. Images come from the knowledge refresh,
which builds and rolls out a new image each time ([knowledge_ingest](../knowledge_ingest/README.md)); Terraform
creates the service from the first one (`knowledge_search_image`) and ignores later image changes.

## Operations

`POST /status` (through user_agent_mcp's knowledge tools) shows the ingest run, the embedding model and each
source's status. A source missing from results is either not given to the caller or failed in the last ingest.
