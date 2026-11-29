"""Who is calling (DEC-0017, FR-SURF-002, FR-SURF-005, FR-IDN-001).

Every request but the agent card and health carries `Authorization: Bearer <the user's Google token>`, obtained by
the A2A surface through its own OAuth client. The router accepts it only when it is a valid Google token of an
account in an allowed domain, not blocked, issued to a client declared under `identity.clients.<surface>` for a
surface marked `a2a: true`. Whatever the environment's identity mode behind the router, this check is mode `oauth`.
The token is never logged and never passed on: behind the router the user is forwarded (DEC-0010).
"""

from collections.abc import Mapping
from typing import Any

from a2a.auth.user import User
from sdlc_config_store import ConfigStore, ConfigUnavailable
from sdlc_identity import GoogleTokens, Identity, IdentitySettings, Rejected, check
from sdlc_logging import audit
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

PUBLIC = ("/healthz", "/.well-known/")
IDENTITY = "sdlc.identity"


class A2AUser(User):
    """The user behind one request, as the A2A SDK sees them: the owner of their tasks."""

    def __init__(self, identity: Identity) -> None:
        self.identity = identity

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def user_name(self) -> str:
        return self.identity.user_id


def a2a_surfaces(config: Mapping[str, Any]) -> set[str]:
    return {s for s, e in (config.get("surfaces") or {}).items() if (e or {}).get("a2a")}


async def verify(headers: Mapping[str, str], config: Mapping[str, Any], tokens: GoogleTokens) -> Identity:
    value = headers.get("authorization") or ""
    token = value[7:].strip() if value[:7].lower() == "bearer " else ""
    if not token:
        raise Rejected("no_token")
    identity = check(await tokens.claims(token), IdentitySettings.from_config(config))
    if identity.surface not in a2a_surfaces(config):
        raise Rejected("not_an_a2a_surface")
    return identity


class RequireUser:
    """ASGI middleware: the A2A endpoints need a verified user; the refusal is audited with its reason."""

    def __init__(self, app: ASGIApp, config: ConfigStore, tokens: GoogleTokens) -> None:
        self.app, self.config, self.tokens = app, config, tokens

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or path.startswith(PUBLIC):
            await self.app(scope, receive, send)
            return
        from starlette.datastructures import Headers

        try:
            bundle = await self.config.acurrent()
            identity = await verify(Headers(scope=scope), bundle.config, self.tokens)
        except Rejected as exc:
            audit("auth.denied", reason=exc.reason, path=path)
            response = JSONResponse(
                {"error": "unauthorized"}, 401, {"WWW-Authenticate": 'Bearer error="invalid_token"'}
            )
            await response(scope, receive, send)
            return
        except ConfigUnavailable:
            audit("auth.denied", reason="config_unavailable", path=path)
            await JSONResponse({"error": "unavailable"}, 503)(scope, receive, send)
            return
        scope[IDENTITY] = identity
        scope["sdlc.config_version"] = bundle.version
        await self.app(scope, receive, send)
