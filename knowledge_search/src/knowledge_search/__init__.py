"""knowledge_mcp: knowledge search over the JSONL knowledge store as an MCP server, filtered by knowledge tags
(Knowledge Search; FR-KNOW-002, FR-KNOW-003, FR-AUTHZ-004, NFR-ARCH-004, DEC-0011, DEC-0022).

Only declared callers (the MCP servers' service accounts, proven by a Google ID token minted for this service)
may call it, at `/mcp`. Every tool takes `filter.tags`, the knowledge tags the calling MCP server resolved for its
user, and refuses a call without it; a record is visible when it carries one of those tags. The server reads no
configuration and knows no users or teams, so any engine that filters by tags can replace it. The store is read
once at start-up from `KNOWLEDGE_PATH`."""

import json
import logging
import os
from dataclasses import dataclass
from typing import Any

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.transport_security import TransportSecuritySettings
from sdlc_identity import GoogleTokens, Rejected
from sdlc_knowledge import QUERY, Embedder, StoreError, embedder_from_env, read_store
from sdlc_service import health_routes
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from knowledge_search.index import HYBRID, KEYWORD, MODES, Index

SERVICE = "knowledge_search"
DEFAULT_PORT = 8083
LOCAL_ENV = "local"
MAX_QUERY = 2000
MAX_TAGS = 500
log = logging.getLogger(SERVICE)


@dataclass(frozen=True)
class Settings:
    env: str
    knowledge_path: str
    public_url: str
    allowed_callers: frozenset[str]
    caller_auth: str  # id_token, or none (local only)

    @classmethod
    def from_env(cls, environ=None) -> "Settings":
        e = os.environ if environ is None else environ
        settings = cls(
            env=e.get("SDLC_ENV", LOCAL_ENV),
            knowledge_path=e.get("KNOWLEDGE_PATH", "/app/knowledge"),
            public_url=e.get("PUBLIC_URL", f"http://localhost:{e.get('PORT', DEFAULT_PORT)}").rstrip("/"),
            allowed_callers=frozenset(a.strip().lower() for a in e.get("ALLOWED_CALLERS", "").split(",") if a.strip()),
            caller_auth=e.get("CALLER_AUTH", "id_token"),
        )
        if settings.caller_auth not in ("id_token", "none"):
            raise SystemExit("CALLER_AUTH must be id_token or none")
        if settings.caller_auth == "none" and settings.env != LOCAL_ENV:
            raise SystemExit("CALLER_AUTH=none is allowed only in the local environment (fail closed)")
        if settings.caller_auth == "id_token" and not settings.allowed_callers:
            raise SystemExit("ALLOWED_CALLERS must name the MCP servers' service accounts (fail closed)")
        return settings


class ToolError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


# Tools ------------------------------------------------------------------------------------------------------------

FILTER = {
    "type": "object",
    "description": "The knowledge tags the caller may read; a record is visible when it carries one of them.",
    "properties": {"tags": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_TAGS}},
    "required": ["tags"],
}


def _schema(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {**properties, "filter": FILTER},
        "required": [*required, "filter"],
        "additionalProperties": False,
    }


TOOLS = [
    types.Tool(
        name="knowledge_search",
        description="Search the visible knowledge by meaning (vector), keyword or both (hybrid).",
        input_schema=_schema(
            {
                "query": {"type": "string", "minLength": 1, "maxLength": MAX_QUERY},
                "mode": {"type": "string", "enum": list(MODES)},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            ("query",),
        ),
    ),
    types.Tool(
        name="knowledge_graph",
        description="The neighbourhood of an entity, found by the words of a name, an entity ID, a search result "
        "ID or a file path; a hint when nothing matches.",
        input_schema=_schema(
            {
                "name": {"type": "string", "maxLength": 200},
                "entity": {"type": "string", "maxLength": 500},
                "depth": {"type": "integer", "minimum": 1, "maximum": 2},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            }
        ),
    ),
    types.Tool(
        name="knowledge_read",
        description="The text of a file (path, optionally in source), or of the section around a search hit (id).",
        input_schema=_schema(
            {
                "id": {"type": "string", "maxLength": 500},
                "path": {"type": "string", "maxLength": 500},
                "source": {"type": "string", "maxLength": 100},
            }
        ),
    ),
    types.Tool(
        name="knowledge_sources",
        description="The visible sources: name, description, tags, kind and last ingest.",
        input_schema=_schema({}),
    ),
]


def _tags(args: dict[str, Any]) -> list[str]:
    f = args.get("filter")
    tags = f.get("tags") if isinstance(f, dict) else None
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags) or len(tags) > MAX_TAGS:
        raise ToolError("filter_required", "every call needs filter.tags, the knowledge tags the caller may read")
    return tags


def _str(args: dict[str, Any], key: str, most: int) -> str:
    value = args.get(key, "")
    if not isinstance(value, str) or len(value) > most:
        raise ToolError("invalid_argument", f"{key} must be text of at most {most} characters")
    return value.strip()


def _int(args: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ToolError("invalid_argument", f"{key} must be an integer from {low} to {high}")
    return value


class Tools:
    def __init__(self, index: Index, embedder: Embedder) -> None:
        self.index, self.embedder = index, embedder

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        tags = _tags(args)
        handler = {
            "knowledge_search": self.search,
            "knowledge_graph": self.graph,
            "knowledge_read": self.read,
            "knowledge_sources": self.sources,
        }.get(name)
        if handler is None:
            raise ToolError("unknown_tool", f"no tool {name!r}")
        return await handler(tags, args)

    async def search(self, tags: list[str], args: dict[str, Any]) -> dict[str, Any]:
        query = _str(args, "query", MAX_QUERY)
        mode = args.get("mode") or HYBRID
        if not query or mode not in MODES:
            raise ToolError("invalid_argument", f"query is 1 to {MAX_QUERY} characters; mode is one of {MODES}")
        limit = _int(args, "limit", 10, 1, 50)
        vector = None
        if mode != KEYWORD:
            if self.embedder.model != self.index.embedding_model:
                raise ToolError("embedding_model_mismatch", "the store was embedded with another model")
            vector = (await self.embedder.embed([query], QUERY))[0]
        hits = self.index.search(mode, tags, limit, query, vector)
        return {
            "results": [
                {
                    "id": h.chunk.id,
                    "source_id": h.chunk.source_id,
                    "classification": h.chunk.classification,
                    "path": h.chunk.path,
                    "link": h.chunk.link,
                    "lines": [h.chunk.start_line, h.chunk.end_line],
                    "heading": h.chunk.heading,
                    "text": h.chunk.text,
                    "score": round(h.score, 6),
                    "tags": list(h.chunk.tags or (f"source:{h.chunk.source_id}",)),
                }
                for h in hits
            ]
        }

    async def graph(self, tags: list[str], args: dict[str, Any]) -> dict[str, Any]:
        entity, name = _str(args, "entity", 500), _str(args, "name", 200)
        if not entity and not name:
            raise ToolError("invalid_argument", "give a name or an entity ID")
        depth, limit = _int(args, "depth", 1, 1, 2), _int(args, "limit", 50, 1, 200)
        return self.index.graph(tags, entity=entity, name=name, depth=depth, limit=limit)

    async def read(self, tags: list[str], args: dict[str, Any]) -> dict[str, Any]:
        ref, path, source = _str(args, "id", 500), _str(args, "path", 500), _str(args, "source", 100)
        if bool(ref) == bool(path):
            raise ToolError("invalid_argument", "give either id (a search result) or path")
        found = self.index.read(tags, ref=ref, path=path, source=source)
        if found is None:
            raise ToolError("not_found", "nothing readable has that id or path")
        return found

    async def sources(self, tags: list[str], args: dict[str, Any]) -> dict[str, Any]:
        m = self.index.manifest
        return {
            "sources": self.index.sources(tags),
            "ingested_at": m.get("finished_at"),
            "embedding": m.get("embedding"),
        }


def _text(result: dict[str, Any]) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=json.dumps(result))]


def mcp_server(tools: Tools) -> Server:
    async def on_list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=TOOLS)

    async def on_call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        caller = ctx.request.scope.get("sdlc.caller", "")
        args = dict(params.arguments or {})
        try:
            result = await tools.call(params.name, args)
        except ToolError as exc:
            log.info("tool", extra={"caller": caller, "tool": params.name, "outcome": exc.code})
            return types.CallToolResult(content=_text({"error": exc.code, "message": exc.message}), is_error=True)
        counts = {k: len(v) for k, v in result.items() if isinstance(v, list)}  # never argument values
        tags = args["filter"]["tags"]
        log.info("tool", extra={"caller": caller, "tool": params.name, "tags": len(tags), "outcome": "ok", **counts})
        return types.CallToolResult(content=_text(result), structured_content=result)

    return Server(
        "knowledge_mcp",
        version="0.1.0",
        instructions="Knowledge search, graph and read, filtered by the knowledge tags each call carries.",
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


# Callers ----------------------------------------------------------------------------------------------------------


class CallerMiddleware:
    """Every request to /mcp must come from a declared caller: an MCP server's service account, proven by a Google
    ID token minted for this service. Health checks are public."""

    def __init__(self, app: ASGIApp, settings: Settings, tokens: GoogleTokens) -> None:
        self.app, self.settings, self.tokens = app, settings, tokens
        self.audiences = {settings.public_url, f"{settings.public_url}/mcp"}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith("/mcp"):
            await self.app(scope, receive, send)
            return
        if self.settings.caller_auth == "none":
            scope["sdlc.caller"] = "local"
            await self.app(scope, receive, send)
            return
        header = Headers(scope=scope).get("authorization") or ""
        token = header[7:].strip() if header[:7].lower() == "bearer " else ""
        try:
            claims = await self.tokens.claims(token)
        except Rejected as exc:
            await self._refuse(scope, receive, send, 401, "unauthenticated", exc.reason)
            return
        account = ((claims.get("email") if claims.get("email_verified") else "") or "").lower()
        if claims.get("kind") != "id" or claims.get("client_id") not in self.audiences:
            await self._refuse(scope, receive, send, 401, "unauthenticated", "wrong_audience")
            return
        if account not in self.settings.allowed_callers:
            await self._refuse(scope, receive, send, 403, "forbidden", "undeclared_caller")
            return
        scope["sdlc.caller"] = account
        await self.app(scope, receive, send)

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send, status: int, code: str, reason: str) -> None:
        log.info("refused", extra={"reason": reason})
        await JSONResponse({"error": code, "message": reason}, status_code=status)(scope, receive, send)


def create_app(
    settings: Settings | None = None,
    index: Index | None = None,
    embedder: Embedder | None = None,
    tokens: GoogleTokens | None = None,
) -> Starlette:
    """With no `index`, only the health route is served (the store is loaded by `main`)."""
    if index is None:
        return Starlette(routes=health_routes(SERVICE))
    assert settings is not None and embedder is not None
    app = mcp_server(Tools(index, embedder)).streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        custom_starlette_routes=health_routes(SERVICE),
    )
    app.add_middleware(CallerMiddleware, settings=settings, tokens=tokens or GoogleTokens())
    return app


def load(settings: Settings) -> Index:
    try:
        return Index(read_store(settings.knowledge_path))
    except StoreError as exc:
        raise SystemExit(f"knowledge store at {settings.knowledge_path} is unusable: {exc}") from exc


def create_service() -> Starlette:
    settings = Settings.from_env()
    return create_app(settings, load(settings), embedder_from_env())
