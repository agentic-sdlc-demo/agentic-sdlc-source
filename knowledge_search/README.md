# knowledge_search

knowledge_mcp: hybrid, vector, keyword and graph search, and reading, over the JSONL knowledge store as an MCP
server, filtered by knowledge tags ([Knowledge Search](../spec/components/knowledge-search.md); FR-KNOW-002,
FR-KNOW-003, FR-AUTHZ-004, NFR-ARCH-004, [DEC-0011](../spec/decisions/DEC-0011.md),
[DEC-0022](../spec/decisions/DEC-0022.md)). Internal-only Cloud Run service; only the MCP servers call it. It reads
no configuration and knows no users or teams, so any engine that keeps tags on records and filters by them can
replace it behind the same tools.

## Architecture

```mermaid
flowchart LR
  M[user_agent_mcp] -- "MCP tools/call, ID token<br/>filter.tags = what the user may read" --> KS
  subgraph KS[knowledge_search: knowledge_mcp]
    A[Caller check<br/>ALLOWED_CALLERS] --> F[Filter by the tags on each record]
    F --> H[Hybrid: embeddings + keywords]
    F --> G[Graph: entities, edges]
  end
  KB[(Knowledge bucket<br/>current.json, stores/ID/)] -- "at start-up, then<br/>every 5 min if changed" --> ST[Store in memory<br/>chunks, entities, edges,<br/>manifest]
  ST -.-> F
  H -. query embedding .-> V[(Vertex AI)]
```

The MCP server resolves the knowledge tags a user (or team run) may read from the configuration; this service
answers from the records carrying one of those tags alone and never decides access itself. Every record carries its
source's tags and the implicit `source:<id>` (stamped by ingest).

`POST /mcp` (Streamable HTTP, stateless, JSON responses) serves four tools; each takes `filter: {tags: [...]}`:

| Tool | Arguments | Returns |
|---|---|---|
| `knowledge_search` | `query`, `mode` (hybrid, vector, keyword), `limit` | Chunks with source, link, lines, heading and tags |
| `knowledge_graph` | `name` (its words, any order) or `entity` (an ID, a search result's ID or a path), `depth` 1-2, `limit` | An entity's neighbourhood, or a `hint` when nothing matches |
| `knowledge_read` | `id` (a search result) or `path` (and `source`) | The file's text, or the section around the hit (at most 50,000 characters) |
| `knowledge_sources` | - | The visible sources with their tags and last ingest |

`GET /healthz` is public. A call without `filter.tags` is refused with `filter_required`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8083` | Port (Cloud Run sets it) |
| `KNOWLEDGE_STORE` | - | The published stores: `gs://<knowledge bucket>` (Google Cloud) or a folder; empty: read `KNOWLEDGE_PATH` |
| `KNOWLEDGE_REFRESH_SECONDS` | `300` | How often `current.json` is checked for a new store (at least 10) |
| `KNOWLEDGE_PATH` | `/app/knowledge` | Without `KNOWLEDGE_STORE` (locally): the store's folder, read once at start-up |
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

The image holds no knowledge ([DEC-0026](../spec/decisions/DEC-0026.md), proposed). In Google Cloud the service
loads the store the knowledge bucket's `current.json` names at start-up and checks `current.json` every
`KNOWLEDGE_REFRESH_SECONDS`; a store that [knowledge_ingest](../knowledge_ingest/README.md) publishes is loaded
beside the one in use and then replaces it, with no restart. Before the first publish it finds nothing.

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
`sdlc-dev-knowledge-search`, which may read the knowledge bucket; `ALLOWED_CALLERS` is the MCP servers' accounts.
Build and deploy it like any other service: build and push the image, set `knowledge_search_image`, plan, apply.

```sh
docker build -f knowledge_search/Dockerfile -t $REPO/knowledge-search:$TAG . && docker push $REPO/knowledge-search:$TAG
```

The log line `knowledge store loaded` names the store in use after each load.

## Operations

`knowledge_sources` (through user_agent_mcp) shows each visible source's tags, status and last ingest. A source
missing from results either carries none of the caller's tags or failed in the last ingest.
