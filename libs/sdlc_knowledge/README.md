# sdlc_knowledge

The [Knowledge Store](../../spec/components/knowledge-store.md)'s first format
([DEC-0011](../../spec/decisions/DEC-0011.md)), shared by `knowledge_ingest` (the only writer) and `knowledge_search`
(the only reader).

```mermaid
flowchart LR
  I[knowledge_ingest] --> F[(chunks.jsonl<br/>entities.jsonl<br/>edges.jsonl<br/>manifest.json)]
  F --> S[knowledge_search]
  E[Embedders: VertexEmbedder, HashEmbedder] --> I & S
```

- `chunks.jsonl`, `entities.jsonl`, `edges.jsonl`: one record per line, each with `source_id` and `classification`;
  reading refuses a record without them.
- `manifest.json`: the ingest run, the embedding model and dimensions, and each source's status.
- `sdlc_knowledge.published` ([DEC-0026](../../spec/decisions/DEC-0026.md), proposed): stores published in the
  knowledge bucket (or a folder) as `stores/<id>/`, written once with the manifest last, and `current.json` naming
  the one in use, rewritten only after the store is complete. `publish` keeps the newest three; `current` and
  `fetch` are what Knowledge Search reads.
- Embedders: `VertexEmbedder` (`gemini-embedding-001` on Vertex AI, 768 dimensions, normalised) and `HashEmbedder`
  (deterministic, no cloud access). `embedder_from_env()` picks one.

| Variable | Default | Meaning |
|---|---|---|
| `EMBEDDINGS` | `vertex` | `vertex` or `hash` |
| `GOOGLE_CLOUD_PROJECT` | - | Vertex AI project |
| `VERTEX_LOCATION` | `europe-west3` | Embedding region |
| `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS` | `gemini-embedding-001`, `768` | Must match between writer and reader |

## Build and test

```sh
cd libs/sdlc_knowledge && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: knowledge_ingest (the only writer), knowledge_search (the only reader).
