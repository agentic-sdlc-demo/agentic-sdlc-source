"""knowledge_mcp (FR-KNOW-002, FR-KNOW-003, FR-AUTHZ-004, NFR-ARCH-004, DEC-0022): declared callers only, the
knowledge tags as the filter on every call, and nothing without a readable tag in results, rankings, graph answers,
reads or source listings."""

import asyncio
import json

import pytest
from knowledge_search.index import Index
from sdlc_identity import GoogleTokens, Rejected
from sdlc_knowledge import DOCUMENT, Chunk, Edge, Entity, HashEmbedder, Store
from starlette.testclient import TestClient

from knowledge_search import SERVICE, TOOLS, Settings, create_app

URL = "https://knowledge-search.example.test"
PROTOCOL = "2026-07-28"
PAY = ["source:pay"]  # the implicit tag of every pay record, tagged or not
TAGS = {"pay": ("pay-code", "source:pay"), "secret": ("secret", "source:secret")}
MCP = "user-agent-mcp@proj.iam.gserviceaccount.com"
EMBEDDER = HashEmbedder(64)
TEXTS = {
    ("pay", "refunds.md"): "Refunds are posted to the ledger within one day.",
    ("pay", "ledger.md"): "The ledger keeps balances for every merchant account.",
    ("secret", "plans.md"): "Refunds will be outsourced next year; ledger migration planned.",
}


def store() -> Store:
    vectors = asyncio.run(EMBEDDER.embed(list(TEXTS.values()), DOCUMENT))
    chunks = [
        Chunk(f"{s}:{p}#L1", s, "internal", p, f"https://x/{p}", 1, 1, "", t, "h", tuple(v), TAGS[s])
        for ((s, p), t), v in zip(TEXTS.items(), vectors, strict=True)
    ]
    entities = [
        Entity("pay:source", "pay", "internal", "source", "Payments", "", "Payment docs", "", TAGS["pay"]),
        Entity("pay:file:refunds.md", "pay", "internal", "file", "refunds.md", "refunds.md", "", "", TAGS["pay"]),
        Entity("pay:concept:ledger", "pay", "internal", "concept", "Ledger", "", "", "", TAGS["pay"]),
        Entity("secret:file:plans.md", "secret", "internal", "file", "plans.md", "plans.md", "", "", TAGS["secret"]),
        Entity("secret:concept:ledger", "secret", "internal", "concept", "Ledger", "", "", "", TAGS["secret"]),
    ]
    edges = [
        Edge("pay", "internal", "pay:file:refunds.md", "pay:concept:ledger", "mentions", "", TAGS["pay"]),
        Edge("secret", "internal", "secret:file:plans.md", "pay:concept:ledger", "mentions", "", TAGS["secret"]),
        Edge("secret", "internal", "secret:file:plans.md", "secret:concept:ledger", "mentions", "", TAGS["secret"]),
    ]
    manifest = {
        "embedding": {"model": EMBEDDER.model, "dimensions": 64},
        "finished_at": "2026-12-01T10:00:00+00:00",
        "sources": {
            "pay": {"status": "ok", "kind": "folder", "tags": list(TAGS["pay"])},
            "secret": {"status": "ok", "kind": "folder", "tags": list(TAGS["secret"])},
        },
    }
    return Store(manifest, chunks, entities, edges)


def jwt_like(name):
    return f"eyJ{name}.payload.signature"


def verify(token):
    token = token.split(".")[0].removeprefix("eyJ")
    if token == "mcp":
        return {"aud": URL, "email": MCP, "email_verified": True, "sub": "1", "exp": 4_000_000_000}
    if token == "other-aud":
        return {"aud": "https://elsewhere", "email": MCP, "email_verified": True, "sub": "1", "exp": 4_000_000_000}
    if token == "stranger":
        return {"aud": URL, "email": "x@proj.iam.gserviceaccount.com", "email_verified": True, "exp": 4_000_000_000}
    raise Rejected("invalid_token")


def client(**overrides) -> TestClient:
    settings = Settings("dev", "-", "", 300, URL, frozenset({MCP}), "id_token")
    tokens = GoogleTokens(verify_id_token=verify)
    app = create_app(overrides.get("settings", settings), Index(store()), overrides.get("embedder", EMBEDDER), tokens)
    return TestClient(app, headers={"Authorization": f"Bearer {jwt_like('mcp')}"})


@pytest.fixture
def c():
    with client() as running:  # the MCP session manager runs in the app's lifespan
        yield running


def tokens_header(name):
    return {"Authorization": f"Bearer {jwt_like(name)}"}


def call(c, tool, headers=None, **arguments):
    """One MCP tools/call; returns (HTTP status, the tool's result or error, is_error)."""
    params = {
        "name": tool,
        "arguments": arguments,
        "_meta": {
            "io.modelcontextprotocol/protocolVersion": PROTOCOL,
            "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {},
        },
    }
    headers = {
        **(headers or {}),
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTOCOL,
        "Mcp-Method": "tools/call",
        "Mcp-Name": tool,
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
    response = c.post("/mcp", json=body, headers=headers)
    if response.status_code != 200:
        return response.status_code, response.json(), True
    reply = response.json()
    if "error" in reply:  # refused by the protocol layer, such as the input schema
        return 200, {"error": "protocol", "message": str(reply["error"])}, True
    result = reply["result"]
    return 200, json.loads(result["content"][0]["text"]), bool(result.get("isError"))


def ok(c, tool, **arguments):
    status, result, error = call(c, tool, **arguments)
    assert status == 200 and not error, result
    return result


def refused(c, tool, **arguments):
    status, result, error = call(c, tool, **arguments)
    assert status == 200 and error, result
    return result["error"]


@pytest.mark.parametrize("mode", ["vector", "keyword", "hybrid"])
def test_results_carry_a_readable_tag_only(c, mode):
    results = ok(c, "knowledge_search", query="refunds ledger", mode=mode, filter={"tags": ["pay-code"]})["results"]
    assert results and {r["source_id"] for r in results} == {"pay"}
    assert results[0]["link"].startswith("https://x/") and results[0]["lines"] == [1, 1]
    assert results[0]["tags"] == ["pay-code", "source:pay"]


def test_one_tag_of_many_is_enough(c):
    results = ok(c, "knowledge_search", query="refunds", mode="keyword", filter={"tags": ["secret", "elsewhere"]})
    assert {r["source_id"] for r in results["results"]} == {"secret"}


def test_an_empty_filter_reads_nothing(c):
    assert ok(c, "knowledge_search", query="refunds", filter={"tags": []})["results"] == []
    assert ok(c, "knowledge_sources", filter={"tags": []})["sources"] == []


ARGS = {
    "knowledge_search": {"query": "refunds"},
    "knowledge_graph": {"name": "ledger"},
    "knowledge_read": {"path": "refunds.md"},
    "knowledge_sources": {},
}


@pytest.mark.parametrize("bad", [None, {}, {"tags": "pay-code"}, {"tags": [1]}, {"sources": ["pay"]}])
@pytest.mark.parametrize("tool", list(ARGS))
def test_a_call_without_tags_is_refused(c, tool, bad):
    args = dict(ARGS[tool])
    if bad is not None:
        args["filter"] = bad
    status, result, error = call(c, tool, **args)
    assert error and result["error"] in ("filter_required", "protocol")


def test_keyword_ranking_ignores_invisible_records():
    index = Index(store())
    alone = Index(Store(store().manifest, [c for c in store().chunks if c.source_id == "pay"], [], []))
    assert [(h.chunk.id, h.score) for h in index.search("keyword", PAY, 5, "refunds ledger", None)] == [
        (h.chunk.id, h.score) for h in alone.search("keyword", PAY, 5, "refunds ledger", None)
    ]


def test_graph_stays_inside_readable_tags(c):
    result = ok(c, "knowledge_graph", name="ledger", depth=2, filter={"tags": ["pay-code"]})
    ids = {n["id"] for n in result["nodes"]}
    assert ids == {"pay:concept:ledger", "pay:file:refunds.md"}
    assert all(not e["from"].startswith("secret") for e in result["edges"])
    assert all(n["tags"] == ["pay-code", "source:pay"] for n in result["nodes"])
    hidden = ok(c, "knowledge_graph", entity="secret:concept:ledger", filter={"tags": ["pay-code"]})
    assert hidden["nodes"] == [] and "hint" in hidden


def test_a_file_reads_whole_and_a_hit_reads_its_section(c):
    whole = ok(c, "knowledge_read", path="refunds.md", filter={"tags": ["pay-code"]})
    assert whole["text"] == TEXTS[("pay", "refunds.md")] and whole["source_id"] == "pay" and not whole["truncated"]
    hit = ok(c, "knowledge_read", id="pay:refunds.md#L1", filter={"tags": ["pay-code"]})
    assert hit["path"] == "refunds.md" and hit["lines"] == [1, 1]
    assert refused(c, "knowledge_read", path="plans.md", filter={"tags": ["pay-code"]}) == "not_found"
    assert refused(c, "knowledge_read", id="secret:plans.md#L1", filter={"tags": ["pay-code"]}) == "not_found"
    assert refused(c, "knowledge_read", filter={"tags": ["pay-code"]}) == "invalid_argument"


def test_overlapping_code_windows_read_once():
    lines = [f"line {n}" for n in range(1, 11)]
    chunks = [
        Chunk("s:a.py#L1", "s", "internal", "a.py", "https://x/a.py", 1, 6, "", "\n".join(lines[0:6]), "h"),
        Chunk("s:a.py#L4", "s", "internal", "a.py", "https://x/a.py", 4, 10, "", "\n".join(lines[3:10]), "h"),
    ]
    index = Index(Store({"sources": {"s": {}}}, chunks, [], []))
    assert index.read(["source:s"], path="a.py")["text"] == "\n".join(lines)
    assert index.read(["source:s"], ref="s:a.py#L4")["lines"] == [1, 10]  # the hit and its neighbour


def test_sources_list_only_visible_ones_with_their_ingest(c):
    found = ok(c, "knowledge_sources", filter={"tags": ["pay-code"]})
    assert [s["source_id"] for s in found["sources"]] == ["pay"]
    pay = found["sources"][0]
    assert pay["name"] == "Payments" and pay["tags"] == ["pay-code", "source:pay"] and pay["status"] == "ok"
    assert found["ingested_at"] == "2026-12-01T10:00:00+00:00"


def test_records_written_before_tags_read_through_their_own_tag():
    s = store()
    s.chunks = [type(c)(**{**c.__dict__, "tags": ()}) for c in s.chunks]
    assert {h.chunk.source_id for h in Index(s).search("keyword", PAY, 5, "refunds ledger", None)} == {"pay"}


@pytest.mark.parametrize(
    ("token", "status", "reason"),
    [("other-aud", 401, "wrong_audience"), ("stranger", 403, "undeclared_caller"), ("garbage", 401, "invalid_token")],
)
def test_only_declared_callers_with_this_audience(c, token, status, reason):
    code, result, _ = call(c, "knowledge_search", tokens_header(token), query="refunds", filter={"tags": PAY})
    assert code == status and result["message"] == reason


def test_no_token_is_refused(c):
    code, _, _ = call(c, "knowledge_search", {"Authorization": ""}, query="x", filter={"tags": PAY})
    assert code == 401


def test_a_different_embedding_model_refuses_vector_queries_but_not_keyword():
    other = HashEmbedder(64)
    other.model = "gemini-embedding-001"
    with client(embedder=other) as c:
        mismatch = refused(c, "knowledge_search", query="refunds", mode="hybrid", filter={"tags": PAY})
        assert mismatch == "embedding_model_mismatch"
        assert ok(c, "knowledge_search", query="refunds", mode="keyword", filter={"tags": PAY})["results"]


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("knowledge_search", {"query": ""}),
        ("knowledge_search", {"query": "x", "mode": "magic"}),
        ("knowledge_search", {"query": "x", "limit": 500}),
        ("knowledge_graph", {}),
    ],
)
def test_invalid_arguments(c, tool, args):
    _, _, error = call(c, tool, **args, filter={"tags": PAY})
    assert error


def test_the_four_tools_are_listed():
    assert [t.name for t in TOOLS] == ["knowledge_search", "knowledge_graph", "knowledge_read", "knowledge_sources"]
    assert all("filter" in t.input_schema["required"] for t in TOOLS)


def test_settings_fail_closed():
    with pytest.raises(SystemExit):
        Settings.from_env({"SDLC_ENV": "dev", "CALLER_AUTH": "none"})
    with pytest.raises(SystemExit):
        Settings.from_env({"SDLC_ENV": "dev"})
    assert Settings.from_env({"CALLER_AUTH": "none"}).caller_auth == "none"


def test_the_published_store_is_read_from_the_bucket_settings():
    settings = Settings.from_env({"SDLC_ENV": "local", "CALLER_AUTH": "none", "KNOWLEDGE_STORE": "gs://b"})
    assert settings.knowledge_store == "gs://b" and settings.refresh_seconds == 300
    assert Settings.from_env({"CALLER_AUTH": "none", "KNOWLEDGE_REFRESH_SECONDS": "1"}).refresh_seconds == 10


def test_a_published_store_is_loaded_and_a_newer_one_replaces_it(tmp_path):
    from sdlc_knowledge import write_store
    from sdlc_knowledge.published import FolderLocation, publish

    from knowledge_search import PublishedKnowledge

    bucket = FolderLocation(tmp_path / "bucket")
    knowledge = PublishedKnowledge(bucket, 300)  # nothing published yet: an empty index, no error
    assert not knowledge.index.chunks and not knowledge.check()
    first = store()
    write_store(tmp_path / "one", first)
    one = publish(bucket, tmp_path / "one", "run-1")
    assert knowledge.check() and knowledge.store_id == one and len(knowledge.index.chunks) == len(first.chunks)
    assert not knowledge.check()  # unchanged pointer: nothing reloaded
    smaller = Store(first.manifest, first.chunks[:1], first.entities, first.edges)
    write_store(tmp_path / "two", smaller)
    two = publish(bucket, tmp_path / "two", "run-2")
    in_use = knowledge.index
    assert knowledge.check() and knowledge.store_id == two
    assert knowledge.index is not in_use and len(knowledge.index.chunks) == 1


def test_search_before_anything_is_published_finds_nothing(tmp_path):
    from sdlc_knowledge.published import FolderLocation

    from knowledge_search import PublishedKnowledge

    settings = Settings("dev", "-", "", 300, URL, frozenset({MCP}), "id_token")
    knowledge = PublishedKnowledge(FolderLocation(tmp_path / "bucket"), 300)
    app = create_app(settings, knowledge, EMBEDDER, GoogleTokens(verify_id_token=verify))
    with TestClient(app, headers={"Authorization": f"Bearer {jwt_like('mcp')}"}) as running:
        status, result, is_error = call(running, "knowledge_search", query="payments", filter={"tags": ["everyone"]})
    assert (status, result, is_error) == (200, {"results": []}, False)


def test_healthz_without_a_store():
    response = TestClient(create_app()).get("/healthz")
    assert response.json()["service"] == SERVICE


def test_graph_finds_an_entity_by_its_title():
    s = store()
    s.entities.append(Entity("pay:file:svc.md", "pay", "internal", "file", "svc.md", "svc.md", "Refund Service"))
    assert Index(s).graph(PAY, name="refund service")["seeds"] == ["pay:file:svc.md"]


# The graph lookup (DEC-0022): by words, by search result IDs and paths, and a hint when nothing matches.


TSX = "web/src/TaskList.tsx"


def lookup_store() -> Store:
    s = store()
    s.entities.extend(
        [
            Entity("pay:file:web/src/TaskList.tsx", "pay", "internal", "file", TSX, TSX),
            Entity("pay:concept:tasklist-app", "pay", "internal", "concept", "Tasklist App", "", "The task list app"),
            Entity("pay:concept:task-list", "pay", "internal", "concept", "Task List", "", "A list of tasks"),
            Entity("pay:symbol:addtask", "pay", "internal", "symbol", "AddTaskInput", "web/src/AddTaskInput.tsx"),
            Entity("secret:concept:task-list-v2", "secret", "internal", "concept", "Task List v2", "", "Next version"),
        ]
    )
    s.edges.append(Edge("pay", "internal", "pay:concept:tasklist-app", "pay:concept:task-list", "contains"))
    return s


@pytest.mark.parametrize(
    "name, first",
    [
        ("task list", "pay:concept:task-list"),  # exact name first
        ("tasklist", "pay:concept:task-list"),  # joined words find "Task List"
        ("Task List app", "pay:concept:tasklist-app"),  # words in any field, any order
        ("app task list", "pay:concept:tasklist-app"),
        ("the task list app", "pay:concept:tasklist-app"),  # filler words dropped
        ("list of tasks", "pay:concept:task-list"),  # a word only in the description counts
        ("TaskList.tsx", "pay:file:web/src/TaskList.tsx"),  # separators ignored
        ("add_task-input", "pay:symbol:addtask"),
    ],
)
def test_names_are_matched_by_their_words(name, first):
    result = Index(lookup_store()).graph(PAY, name=name)
    assert result["seeds"][0] == first and "hint" not in result


def test_a_name_never_finds_or_suggests_an_unreadable_entity():
    index = Index(lookup_store())
    assert "secret:concept:task-list-v2" not in index.graph(PAY, name="task list")["seeds"]
    missing = index.graph(PAY, name="task list v2")
    assert missing["seeds"] == [] and missing["nodes"] == []
    assert "Task List v2" not in missing["hint"] and "Task List" in missing["hint"]


def test_an_empty_lookup_explains_itself():
    result = Index(lookup_store()).graph(PAY, name="Tasklist App architecture")
    assert result["seeds"] == []
    assert result["hint"].startswith("No readable entity has all of: tasklist, app, architecture.")
    assert "Tasklist App" in result["hint"]
    assert "hint" in Index(lookup_store()).graph(PAY, name="--")


def test_search_result_ids_and_paths_lead_to_the_file():
    index = Index(lookup_store())
    assert index.graph(PAY, entity="pay:web/src/TaskList.tsx#L12")["seeds"] == ["pay:file:web/src/TaskList.tsx"]
    assert index.graph(PAY, entity="pay:refunds.md#L1-9")["seeds"] == ["pay:file:refunds.md"]
    assert index.graph(PAY, entity="web/src/TaskList.tsx")["seeds"] == ["pay:file:web/src/TaskList.tsx"]
    hidden = index.graph(PAY, entity="secret:plans.md#L1")
    assert hidden["seeds"] == [] and hidden["nodes"] == [] and "hint" in hidden
    assert index.graph(PAY, entity="plans.md")["seeds"] == []  # the path exists only in another source


def test_the_graph_route_returns_the_hint(c):
    result = ok(c, "knowledge_graph", name="no such thing anywhere", filter={"tags": PAY})
    assert result["seeds"] == [] and result["hint"].startswith("No readable entity has all of")
