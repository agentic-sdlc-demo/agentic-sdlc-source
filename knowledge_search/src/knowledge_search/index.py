"""The in-memory index over the JSONL store, and the queries (FR-KNOW-002, FR-AUTHZ-004).

Every query first narrows the store to the readable sources and only then scores: vectors are compared, and
keyword statistics (document frequencies, average length) are computed, over readable chunks alone, so neither
results nor their ranking depend on records the caller may not read."""

import math
import re
from collections import Counter, deque
from collections.abc import Collection, Sequence
from dataclasses import dataclass

import numpy as np
from sdlc_knowledge import Chunk, Entity, Store, tokens

VECTOR, KEYWORD, HYBRID = "vector", "keyword", "hybrid"
MODES = (VECTOR, KEYWORD, HYBRID)
K1, B = 1.2, 0.75
RRF_K = 60
POOL = 50  # candidates from each side of a hybrid query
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
        self.by_source: dict[str, np.ndarray] = {}
        for i, c in enumerate(self.chunks):
            self.by_source.setdefault(c.source_id, []).append(i)  # type: ignore[arg-type]
        self.by_source = {s: np.array(ix, dtype=np.int64) for s, ix in self.by_source.items()}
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
        self.adjacent: dict[str, list[tuple[str, str, str, str]]] = {}  # id -> (from, to, kind, source)
        for e in store.edges:
            for node in (e.from_id, e.to_id):
                self.adjacent.setdefault(node, []).append((e.from_id, e.to_id, e.kind, e.source_id))

    @property
    def embedding_model(self) -> str:
        return (self.manifest.get("embedding") or {}).get("model", "")

    def readable(self, sources: Collection[str]) -> np.ndarray:
        parts = [self.by_source[s] for s in sorted(set(sources)) if s in self.by_source]
        return np.sort(np.concatenate(parts)) if parts else np.array([], dtype=np.int64)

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
        self, mode: str, sources: Collection[str], limit: int, query: str, vector: Sequence[float] | None
    ) -> list[Hit]:
        rows = self.readable(sources)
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
        self, sources: Collection[str], *, entity: str = "", name: str = "", depth: int = 1, limit: int = 100
    ) -> dict:
        """The neighbourhood of an entity (by entity ID, search result ID or file path) or of the entities with every
        word of `name` (DEC-0022), within the readable sources: no node or edge of another source is visited or
        returned. With no starting point, `hint` says why and, for a name, offers readable names sharing a word."""
        readable = set(sources)

        def visible(node: str) -> bool:
            e = self.entities.get(node)
            return e is not None and e.source_id in readable

        hint = ""
        if entity:
            seeds = self._by_id(entity.strip(), readable, visible)
            if not seeds:
                hint = "No readable entity has that ID or path. Look it up by name instead."
        else:
            seeds, hint = self._by_name(name, readable)
        seen, edges = set(seeds), set()
        queue = deque((s, 0) for s in seeds)
        while queue and len(seen) < limit:
            node, d = queue.popleft()
            if d >= depth:
                continue
            for a, b, kind, source in self.adjacent.get(node, ()):
                if source not in readable or not (visible(a) and visible(b)):
                    continue
                edges.add((a, b, kind))
                other = b if a == node else a
                if other not in seen and len(seen) < limit:
                    seen.add(other)
                    queue.append((other, d + 1))
        nodes = [self.entities[n] for n in sorted(seen)]
        return {
            "seeds": seeds,
            "nodes": [
                {k: getattr(e, k) for k in ("id", "kind", "name", "path", "description", "source_id")} for e in nodes
            ],
            "edges": [{"from": a, "to": b, "kind": k} for a, b, k in sorted(edges) if a in seen and b in seen],
            **({"hint": hint} if hint else {}),
        }

    def _by_id(self, ref: str, readable: set[str], visible) -> list[str]:
        """An entity ID; a search result's ID (`<source>:<path>#L<n>`), mapped to its file; or a file path, in any
        readable source."""
        if visible(ref):
            return [ref]
        chunk = CHUNK_ID.match(ref)
        if chunk:
            found = self.files.get((chunk["source"], chunk["path"]))
            return [found] if found and visible(found) else []
        return sorted(self.files[(s, ref)] for s in readable if (s, ref) in self.files)[:SEEDS]

    def _by_name(self, name: str, readable: set[str]) -> tuple[list[str], str]:
        """Entities of readable sources with every word of `name` in their name, path or description. Exact names
        first, then all words in the name, in the path, in the description; shorter names first. With no match,
        a hint naming readable entities that share a word."""
        wanted = words(name)
        if not wanted:
            return [], "Give a name with at least one letter or digit."
        whole = "".join(wanted)
        ranked = []
        for e in self.entities.values():
            if e.source_id not in readable:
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
            if e.source_id not in readable or e.kind == "source":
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
