"""The one A2A entry point to user_agent, for Gemini Enterprise and every other surface that speaks A2A (DEC-0017,
FR-SURF-002, FR-SURF-003, FR-SURF-005).

- `GET /.well-known/agent-card.json` (public): the agent card. Skills: user_agent's chat and its workflows; one
  JSON-RPC interface for A2A 1.0 and v0.3 (Gemini Enterprise speaks v0.3), and an OAuth 2.0 scheme with Google's
  endpoints for clients that read it.
- `POST /` (A2A JSON-RPC: message send and stream, task get and cancel): only for a user whose Google token was
  issued to a client declared for an A2A surface (auth.py). Each message is one turn of the user's user_agent session
  on Agent Runtime, called with the router's own service account (executor.py); the token goes no further.
- Tasks and conversations are kept under `a2a/` of the artifact bucket (store.py), so a task waiting on the user is
  found again after Cloud Run scaled to zero.
"""

from typing import Any

from a2a.server.context import ServerCallContext
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import ServerCallContextBuilder, create_agent_card_routes, create_jsonrpc_routes
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    AuthorizationCodeOAuthFlow,
    OAuth2SecurityScheme,
    OAuthFlows,
    SecurityRequirement,
    SecurityScheme,
    StringList,
)
from sdlc_config_store import ConfigStore, source_from_url
from sdlc_identity import GoogleTokens
from sdlc_service import health_routes
from sdlc_service.objects import DirObjects, GcsObjects
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request

from a2a_router.auth import IDENTITY, A2AUser, RequireUser
from a2a_router.engine import Credentials, Engine
from a2a_router.executor import UserAgentExecutor
from a2a_router.settings import Settings
from a2a_router.store import Conversations, ObjectTaskStore

SERVICE = "a2a_router"
DEFAULT_PORT = 8082
PREFIX = "a2a"
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
SKILLS = (
    ("chat", "Ask and brainstorm", "Questions about your systems, requirements, designs and code, answered from the "
     "knowledge you may read, with sources."),
    ("features_and_stories", "Features and user stories", "Draft a feature with its user stories from an idea, "
     "reviewed, then approved and created in Jira."),
    ("design_specification", "Design specification", "Draft and review a design from an approved feature, then "
     "commit it to the feature's branch on your approval."),
    ("implementation_plan", "Implementation plan", "Plan each target repository's change from the design, commit it on "
     "your approval, then open the feature's pull request into main."),
    ("implementation", "Implementation and reviews", "Once the feature is merged, ci_workflow_agent implements it and "
     "reviews the pull requests; revise with feedback and follow the runs."),
)  # fmt: skip


def agent_card(public_url: str) -> AgentCard:
    url = f"{public_url}/"
    oauth = OAuth2SecurityScheme(
        description="Sign in with your organisation's Google account.",
        flows=OAuthFlows(
            authorization_code=AuthorizationCodeOAuthFlow(
                authorization_url=GOOGLE_AUTH,
                token_url=GOOGLE_TOKEN,
                scopes={"openid": "Your account ID", "email": "Your email address"},
            )
        ),
    )
    return AgentCard(
        name="Agentic SDLC",
        description="Your software delivery assistant: features and stories, designs, plans and implementations, "
        "with your own identity and permissions.",
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0"),
            AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="0.3"),
        ],
        capabilities=AgentCapabilities(streaming=True, push_notifications=False),
        security_schemes={"google": SecurityScheme(oauth2_security_scheme=oauth)},
        security_requirements=[SecurityRequirement(schemes={"google": StringList(list=["openid", "email"])})],
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[AgentSkill(id=i, name=n, description=d, tags=["sdlc"]) for i, n, d in SKILLS],
    )


class VerifiedUser(ServerCallContextBuilder):
    """The SDK's call context gets the user RequireUser verified; nothing is read from the request body."""

    def build(self, request: Request) -> ServerCallContext:
        # The SDK reads the requested protocol version (A2A-Version) from the headers; the token stays out.
        headers = {k: v for k, v in request.headers.items() if k.lower() not in ("authorization", "cookie")}
        return ServerCallContext(user=A2AUser(request.scope[IDENTITY]), state={"headers": headers})


def create_app(settings: Settings | None = None, **overrides: Any) -> Starlette:
    """The ASGI app. Without overrides it loads the active configuration first, and refuses to start when no verified
    bundle can be loaded (FR-CFG-001)."""
    settings = settings or Settings.from_env()
    config = overrides.get("config") or ConfigStore(
        source_from_url(settings.config_source), settings.env, settings.config_refresh_seconds
    )
    if "config" not in overrides:
        config.load()
    tokens = overrides.get("tokens") or GoogleTokens()
    objects = overrides.get("objects") or (
        GcsObjects(settings.store_bucket, PREFIX) if settings.store_bucket else DirObjects(settings.store_dir, PREFIX)
    )
    engine = overrides.get("engine") or Engine(
        settings.agent_url, Credentials() if settings.agent_auth == "google" else None
    )
    card = agent_card(settings.public_url)
    handler = DefaultRequestHandler(
        agent_executor=UserAgentExecutor(engine, Conversations(objects), settings.sdlc_ui_url),
        task_store=ObjectTaskStore(objects),
        agent_card=card,
    )
    routes = [
        *health_routes(SERVICE),
        *create_agent_card_routes(card),
        *create_jsonrpc_routes(handler, "/", context_builder=VerifiedUser(), enable_v0_3_compat=True),
    ]
    app = Starlette(routes=routes, middleware=[Middleware(RequireUser, config=config, tokens=tokens)])
    app.state.config, app.state.engine = config, engine
    return app
