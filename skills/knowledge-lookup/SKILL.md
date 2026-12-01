---
name: knowledge-lookup
description: Find, explore and read what the platform's knowledge sources say about systems, requirements, decisions, designs and code, within the sources this user may read, and cite it. Load it before answering any question that needs that knowledge.
metadata:
  adk_additional_tools: [knowledge_search, knowledge_graph, knowledge_read, knowledge_sources]
---

# Knowledge lookup

Look things up in the knowledge sources the user may read, and answer from what you found. You only ever see those
sources: what you cannot find may still exist elsewhere, so never claim it does not.

## The tools

- `knowledge_search(query, mode?, limit?)`: chunks of files, ranked.
  - `hybrid` (the default) for questions in words: "how are refunds posted".
  - `keyword` for exact names and IDs: `FR-KNOW-004`, `DEC-0018`, `TaskList`, `rateLimit.ts`.
  - Each hit has an `id`, its `path`, a `link`, the `lines` and its `text` (at most about 2,000 characters).
- `knowledge_graph(name? | entity?, depth?)`: how things relate: files, sections, code symbols and concepts.
  - `name`: one to three words of what you look for ("task list", "refund service"). Every word must appear, in any
    order; fewer words find more. Do not pass a sentence.
  - `entity`: an entity ID from an earlier graph answer, the `id` of a search hit, or a file path.
  - `depth` 2 only when one hop is not enough.
  - When nothing matches, the answer has a `hint` with names that exist: retry once with one of them.
- `knowledge_read(id | path)`: the whole section around a search hit (`id`), or a whole file (`path`). Use it only
  when a hit's text is cut off or you need the surrounding detail.
- `knowledge_sources()`: which sources this user can read here, with their tags and when they were last ingested.
  Use it when the user asks what you can see, or when a search finds nothing and you need to say why.

## How to look things up

1. Start with one `knowledge_search`. Rephrase or switch mode once if the hits are off.
2. Use `knowledge_graph` when the question is about how things connect (what calls, contains, implements or depends
   on what), starting from a name or a hit's `id`.
3. Read further (`knowledge_read`) only when the hits do not hold the answer.
4. One to three lookups usually answer a question. Stop once you can answer; do not repeat a lookup that found
   nothing.

## Answering

- Answer from what you found, briefly. Cite each fact as a Markdown link, `[path](link)`.
- Say plainly when the readable sources do not answer the question, and what you searched for.
- Never invent a source, a path or a link, and never cite something you did not read in a result.
- Results carry `tags`: the knowledge tags of their source. A design records the tags of the sources it was
  grounded in (its `Knowledge tags` row).
