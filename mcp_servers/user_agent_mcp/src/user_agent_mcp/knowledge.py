"""The relay to knowledge_mcp, Knowledge Search as an MCP server (NFR-ARCH-004, FR-KNOW-002; DEC-0011, DEC-0022).

user_agent_mcp runs no knowledge query itself and holds no store credentials. It calls knowledge_mcp's tools with
the filter it resolved from the caller's effective policy, the readable knowledge tags, and proves itself with its
own service account's Google ID token (from the metadata server), never the user's. Each call is one stateless MCP
`tools/call` request (Streamable HTTP, JSON response)."""

import base64
import itertools
import json
import time
from typing import Any

import httpx

from user_agent_mcp.errors import ToolError

METADATA_IDENTITY = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
REFRESH_BEFORE = 300  # seconds before expiry
PROTOCOL = "2026-07-28"
CLIENT = {"name": "user_agent_mcp", "version": "0.1.0"}
PASSED_ON = {"invalid_argument": "invalid_argument", "not_found": "not_found"}  # knowledge_mcp's codes the agent sees


def _expiry(token: str) -> float:
    try:
        payload = token.split(".")[1]
        return float(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["exp"])
    except (IndexError, KeyError, ValueError):
        return 0.0


class KnowledgeClient:
    def __init__(self, url: str, auth: str = "id_token", http: httpx.AsyncClient | None = None) -> None:
        self.url = url.rstrip("/")
        self.auth = auth
        self.http = http or httpx.AsyncClient(timeout=20)
        self._token: tuple[str, float] | None = None
        self._ids = itertools.count(1)

    async def _id_token(self) -> str:
        if self._token and self._token[1] - REFRESH_BEFORE > time.time():
            return self._token[0]
        response = await self.http.get(
            METADATA_IDENTITY,
            params={"audience": self.url, "format": "full"},
            headers={"Metadata-Flavor": "Google"},
        )
        response.raise_for_status()
        token = response.text.strip()
        self._token = (token, _expiry(token))
        return token

    async def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """One knowledge_mcp tool call; its result, or a ToolError in the agent's terms."""
        request = {
            "jsonrpc": "2.0",
            "id": next(self._ids),
            "method": "tools/call",
            "params": {
                "name": tool,
                "arguments": arguments,
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": PROTOCOL,
                    "io.modelcontextprotocol/clientInfo": CLIENT,
                    "io.modelcontextprotocol/clientCapabilities": {},
                },
            },
        }
        headers = {
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL,
            "Mcp-Method": "tools/call",
            "Mcp-Name": tool,
        }
        try:
            if self.auth == "id_token":
                headers["Authorization"] = f"Bearer {await self._id_token()}"
            response = await self.http.post(f"{self.url}/mcp", json=request, headers=headers)
            reply = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as exc:
            raise ToolError("knowledge_unavailable", "knowledge search is unavailable; try again later") from exc
        result = reply.get("result") if isinstance(reply, dict) else None
        if not isinstance(result, dict):
            raise ToolError("knowledge_unavailable", "knowledge search is unavailable; try again later")
        payload = result.get("structuredContent")
        if not isinstance(payload, dict):
            try:
                payload = json.loads(result["content"][0]["text"])
            except (KeyError, IndexError, TypeError, ValueError):
                payload = {}
        if result.get("isError"):
            code = PASSED_ON.get(str(payload.get("error")))
            if code is None:  # filter_required, a model mismatch or anything else is the platform's fault
                raise ToolError("knowledge_unavailable", "knowledge search is unavailable; try again later")
            raise ToolError(code, str(payload.get("message") or code.replace("_", " ")))
        return payload
