"""The in-memory index over the JSONL store, and the queries (FR-KNOW-002, FR-AUTHZ-004, DEC-0022).

Every query names the readable knowledge tags; a record is visible when it carries one of them. Each query first
narrows the store to the visible records and only then scores: vectors are compared, and keyword statistics
(document frequencies, average length) are computed, over visible chunks alone, so neither results nor their
ranking depend on records the caller may not read. The index knows no users, teams or configuration."""

import math
import re
from collections import Counter, deque
from collections.abc import Collection, Sequence
from dataclasses import dataclass

import numpy as np
from sdlc_knowledge import SOURCE_TAG, Chunk, Edge, Entity, Store, tags_of, tokens

VECTOR, KEYWORD, HYBRID = "vector", "keyword", "hybrid"
MODES = (VECTOR, KEYWORD, HYBRID)
K1, B = 1.2, 0.75
RRF_K = 60
POOL = 50  # candidates from each side of a hybrid query
READ_CHARS = 50_000  # the most knowledge_read returns
SEEDS = 5  # starting points of a graph lookup
SUGGESTIONS = 5  # names offered when a lookup finds nothing
WORD = re.compile(r"[a-z0-9]+")
STOP_WORDS = frozenset({"a", "an", "and", "the", "of", "for", "in", "on", "to", "with", "about", "how", "what"})
CHUNK_ID = re.compile(r"^(?P<source>[^:]+):(?P<path>.+)#L\d+(?:-\d+)?$")


def words(text: str) -> list[str]:
    """Lower-case words, split at anything not a letter or digit (`_`, `-`, `/`, `.`, spaces); common filler
    words are dropped when others remain."""
    found = WORD.findall(text.lower())
    kept = [w for w in found if w not in STOP_WORDS]
    return list(dict.fromkeys(kept or found))


@dataclass(frozen=True)
class _Fields:
    """An entity's name, path and description, lower-cased and with separators removed, for word lookup: a word
    is in a field when it is in either form, so "task list" finds `TaskList` and "tasklist" finds "Task List"."""

    name: str
    name_joined: str
    path: str
    path_joined: str
    description: str
    description_joined: str

    @classmethod
    def of(cls, e: Entity) -> "_Fields":
        def both(text: str) -> tuple[str, str]:
            low = text.lower()
            return low, re.sub(r"[^a-z0-9]", "", low)

        return cls(*both(e.name), *both(e.path), *both(e.description))

    def has(self, field: str, word: str) -> bool:
        return word in getattr(self, field) or word in getattr(self, f"{field}_joined")


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float


class Index:
    def __init__(self, store: Store) -> None:
        self.manifest = store.manifest
        self.chunks = store.chunks
        by_tag: dict[str, list[int]] = {}
        for i, c in enumerate(self.chunks):
            for tag in tags_of(c):
                by_tag.setdefault(tag, []).append(i)
        self.by_tag = {tag: np.array(ix, dtype=np.int64) for tag, ix in by_tag.items()}
        self.by_file: dict[tuple[str, str], list[Chunk]] = {}
        for c in self.chunks:
            self.by_file.setdefault((c.source_id, c.path), []).append(c)
        for kept in self.by_file.values():
            kept.sort(key=lambda c: (c.start_line, c.end_line))
        self.chunk_ids = {c.id: c for c in self.chunks}
        dims = len(self.chunks[0].embedding) if self.chunks else 0
        self.vectors = np.array([c.embedding for c in self.chunks], dtype=np.float32).reshape(len(self.chunks), dims)
        self.terms = [Counter(tokens(f"{c.path} {c.heading} {c.text}")) for c in self.chunks]
        self.lengths = np.array([sum(t.values()) for t in self.terms], dtype=np.float32)
        self.postings: dict[str, set[int]] = {}
        for i, t in enumerate(self.terms):
            for term in t:
                self.postings.setdefault(term, set()).add(i)
        self.entities: dict[str, Entity] = {e.id: e for e in store.entities}
        self.fields: dict[str, _Fields] = {e.id: _Fields.of(e) for e in store.entities}
        self.files: dict[tuple[str, str], str] = {
            (e.source_id, e.path): e.id for e in store.entities if e.kind == "file" and e.path
        }
        self.adjacent: dict[str, list[Edge]] = {}
        for e in store.edges:
            for node in (e.from_id, e.to_id):
                self.adjacent.setdefault(node, []).append(e)

    @property
    def embedding_model(self) -> str:
        return (self.manifest.get("embedding") or {}).get("model", "")

    def readable(self, tags: Collection[str]) -> np.ndarray:
        """The chunks carrying one of the tags."""
        parts = [self.by_tag[t] for t in sorted(set(tags)) if t in self.by_tag]
        return np.unique(np.concatenate(parts)) if parts else np.array([], dtype=np.int64)

    @staticmethod
    def _visible(tags: set[str]):
        return lambda record: bool(tags.intersection(tags_of(record)))

    def _vector(self, rows: np.ndarray, query: Sequence[float], limit: int) -> list[tuple[int, float]]:
        if not len(rows):
            return []
        scores = self.vectors[rows] @ np.asarray(query, dtype=np.float32)
        top = np.argsort(-scores)[:limit]
        return [(int(rows[i]), float(scores[i])) for i in top]

    def _keyword(self, rows: np.ndarray, query: str, limit: int) -> list[tuple[int, float]]:
        terms = list(dict.fromkeys(tokens(query)))
        if not len(rows) or not terms:
            return []
        allowed = set(rows.tolist())
        n, avg = len(rows), float(self.lengths[rows].mean()) or 1.0
        scores: dict[int, float] = {}
        for term in terms:
            docs = self.postings.get(term, set()) & allowed
            if not docs:
                continue
            idf = math.log(1 + (n - len(docs) + 0.5) / (len(docs) + 0.5))
            for i in docs:
                tf = self.terms[i][term]
                length = float(self.lengths[i])
                scores[i] = scores.get(i, 0.0) + idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / avg))
        return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]

    def search(
        self, mode: str, tags: Collection[str], limit: int, query: str, vector: Sequence[float] | None
    ) -> list[Hit]:
        rows = self.readable(tags)
        if mode == VECTOR:
            ranked = self._vector(rows, vector or (), limit)
        elif mode == KEYWORD:
            ranked = self._keyword(rows, query, limit)
        else:
            fused: dict[int, float] = {}
            for side in (self._vector(rows, vector or (), POOL), self._keyword(rows, query, POOL)):
                for rank, (i, _) in enumerate(side):
                    fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + rank + 1)
            ranked = sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
        return [Hit(self.chunks[i], score) for i, score in ranked]

    def graph(
        self, tags: Collection[str], *, entity: str = "", name: str = "", depth: int = 1, limit: int = 100
    ) -> dict:
        """The neighbourhood of an entity (by entity ID, search result ID or file path) or of the entities with every
        word of `name` (DEC-0022), among the records carrying one of `tags`: no other node or edge is visited or
        returned. With no starting point, `hint` says why and, for a name, offers visible names sharing a word."""
        shown = self._visible(set(tags))

        def visible(node: str) -> bool:
            e = self.entities.get(node)
            return e is not None and shown(e)

        hint = ""
        if entity:
            seeds = self._by_id(entity.strip(), visible)
            if not seeds:
                hint = "No readable entity has that ID or path. Look it up by name instead."
        else:
            seeds, hint = self._by_name(name, visible)
        seen, edges = set(seeds), set()
        queue = deque((s, 0) for s in seeds)
        while queue and len(seen) < limit:
            node, d = queue.popleft()
            if d >= depth:
                continue
            for edge in self.adjacent.get(node, ()):
                a, b = edge.from_id, edge.to_id
                if not (shown(edge) and visible(a) and visible(b)):
                    continue
                edges.add((a, b, edge.kind))
                other = b if a == node else a
                if other not in seen and len(seen) < limit:
                    seen.add(other)
                    queue.append((other, d + 1))
        nodes = [self.entities[n] for n in sorted(seen)]
        return {
            "seeds": seeds,
            "nodes": [
                {
                    **{k: getattr(e, k) for k in ("id", "kind", "name", "path", "description", "source_id")},
                    "tags": list(tags_of(e)),
                }
                for e in nodes
            ],
            "edges": [{"from": a, "to": b, "kind": k} for a, b, k in sorted(edges) if a in seen and b in seen],
            **({"hint": hint} if hint else {}),
        }

    def _by_id(self, ref: str, visible) -> list[str]:
        """An entity ID; a search result's ID (`<source>:<path>#L<n>`), mapped to its file; or a file path, among
        visible entities."""
        if visible(ref):
            return [ref]
        chunk = CHUNK_ID.match(ref)
        if chunk:
            found = self.files.get((chunk["source"], chunk["path"]))
            return [found] if found and visible(found) else []
        return sorted(i for (_, path), i in self.files.items() if path == ref and visible(i))[:SEEDS]

    def _by_name(self, name: str, visible) -> tuple[list[str], str]:
        """Visible entities with every word of `name` in their name, path or description. Exact names
        first, then all words in the name, in the path, in the description; shorter names first. With no match,
        a hint naming readable entities that share a word."""
        wanted = words(name)
        if not wanted:
            return [], "Give a name with at least one letter or digit."
        whole = "".join(wanted)
        ranked = []
        for e in self.entities.values():
            if not visible(e.id):
                continue
            f = self.fields[e.id]
            if not all(f.has("name", w) or f.has("path", w) or f.has("description", w) for w in wanted):
                continue
            in_name = all(f.has("name", w) for w in wanted)
            in_path = all(f.has("path", w) for w in wanted)
            rank = 0 if f.name_joined == whole else 1 if in_name else 2 if in_path else 3
            ranked.append((rank, len(e.name), e.id))
        if ranked:
            return [i for _, _, i in sorted(ranked)[:SEEDS]], ""
        shared = []
        for e in self.entities.values():
            if e.kind == "source" or not visible(e.id):
                continue
            f = self.fields[e.id]
            n = sum(1 for w in wanted if f.has("name", w))
            if n:
                shared.append((-n, len(e.name), e.name))
        names: dict[str, str] = {}  # the best-ranked spelling of each name, ignoring case
        for _, _, n in sorted(shared):
            names.setdefault(n.lower(), n)
            if len(names) == SUGGESTIONS:
                break
        hint = f"No readable entity has all of: {', '.join(wanted)}."
        if names:
            hint += f" Names sharing a word: {'; '.join(names.values())}. Try one of them, or fewer words."
        else:
            hint += " Try fewer or other words, or knowledge_search."
        return [], hint

    def read(self, tags: Collection[str], *, ref: str = "", path: str = "", source: str = "") -> dict | None:
        """The text of a visible file (`path`, optionally in `source`), or of the section around a search hit (`ref`, a
        chunk ID): the chunks under the hit's heading, or for a window of code the hit and its neighbours. At most
        READ_CHARS characters. None when nothing visible matches."""
        shown = self._visible(set(tags))
        if ref:
            hit = self.chunk_ids.get(ref)
            if hit is None or not shown(hit):
                return None
            siblings = self.by_file[(hit.source_id, hit.path)]
            if hit.heading:
                picked = [c for c in siblings if c.heading == hit.heading]
            else:
                at = siblings.index(hit)
                picked = siblings[max(at - 1, 0) : at + 2]
            key = (hit.source_id, hit.path)
        else:
            keys = sorted(k for k in self.by_file if k[1] == path and (not source or k[0] == source))
            keys = [k for k in keys if shown(self.by_file[k][0])]
            if not keys:
                return None
            key, picked = keys[0], self.by_file[keys[0]]
        text = _stitch(picked)
        first = picked[0]
        return {
            "source_id": key[0],
            "path": key[1],
            "link": first.link,
            "lines": [picked[0].start_line, max(c.end_line for c in picked)],
            "tags": list(tags_of(first)),
            "text": text[:READ_CHARS],
            "truncated": len(text) > READ_CHARS,
            **({"other_sources": [k[0] for k in keys[1:]]} if not ref and len(keys) > 1 else {}),
        }

    def sources(self, tags: Collection[str]) -> list[dict]:
        """The sources with at least one visible record kind: their name, description, tags and last ingest
        (FR-KNOW-003). Visibility follows the tags the manifest lists for the source, or its own tag."""
        wanted = set(tags)
        names = {e.source_id: e for e in self.entities.values() if e.kind == "source"}
        out = []
        for source_id, status in sorted((self.manifest.get("sources") or {}).items()):
            source_tags = set(status.get("tags") or ()) | {f"{SOURCE_TAG}{source_id}"}
            if not wanted & source_tags:
                continue
            entity = names.get(source_id)
            out.append(
                {
                    "source_id": source_id,
                    "name": entity.name if entity else source_id,
                    "description": entity.description if entity else "",
                    "tags": sorted(source_tags),
                    **{k: status.get(k) for k in ("kind", "status", "revision", "files", "chunks")},
                    "ingested_at": self.manifest.get("finished_at"),
                }
            )
        return out


def _stitch(chunks: list[Chunk]) -> str:
    """The text of chunks in line order, overlapping lines once (code windows overlap by a few lines)."""
    lines: dict[int, str] = {}
    for c in chunks:
        body = c.text.split("\n")
        if len(body) != c.end_line - c.start_line + 1:  # not line-exact: keep the text as it is
            lines.setdefault(c.start_line, c.text)
            continue
        for n, line in enumerate(body, c.start_line):
            lines.setdefault(n, line)
    return "\n".join(lines[n] for n in sorted(lines))
