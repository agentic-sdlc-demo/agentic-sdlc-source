"""The A2A router with faked Google tokens and a faked user_agent engine (DEC-0017, FR-SURF-002, FR-SURF-003,
FR-SURF-005): only a user whose token was issued to a declared A2A client gets in; a conversation is one session of
that user; a workflow question becomes input-required and the reply answers it; the token goes no further."""

import json
import logging

import pytest
from a2a_router.settings import Settings
from sdlc_config_store import ConfigStore, DirSource, make_bundle, make_pointer
from sdlc_identity import GoogleTokens
from sdlc_logging import AUDIT_LOGGER
from sdlc_service.objects import DirObjects
from starlette.testclient import TestClient

from a2a_router import SERVICE, create_app

NOW = 1_800_000_000
GE_CLIENT = "111-ge.apps.googleusercontent.com"
TOKENS = {  # token -> what Google's tokeninfo would say
    "ada-ge": {"sub": "1001", "email": "ada@example.test", "aud": GE_CLIENT},
    "grace-ge": {"sub": "1002", "email": "grace@example.test", "aud": GE_CLIENT},
    "ada-other-app": {"sub": "1001", "email": "ada@example.test", "aud": "999-other.apps.googleusercontent.com"},
    "mallory-ge": {"sub": "1003", "email": "mallory@evil.test", "aud": GE_CLIENT},
    "ada-ui-client": {"sub": "1001", "email": "ada@example.test", "aud": "222-ui.apps.googleusercontent.com"},
}
CONFIG = {
    "identity": {
        "mode": "caller_token",
        "allowed_domains": ["example.test"],
        "callers": {"sdlc_ui": ["ui@p.iam.gserviceaccount.com"]},
        "clients": {"gemini_enterprise": [GE_CLIENT], "sdlc_ui": ["222-ui.apps.googleusercontent.com"]},
    },
    "surfaces": {
        "sdlc_ui": {"tool_groups": []},
        "gemini_enterprise": {"a2a": True, "tool_groups": []},
    },
    "blocked": [],
}


async def introspect(token: str) -> dict:
    from sdlc_identity import Rejected

    if token not in TOKENS:
        raise Rejected("invalid_token")
    return {**TOKENS[token], "exp": str(NOW + 3600), "email_verified": "true", "scope": "openid email"}


class FakeEngine:
    """user_agent on Agent Runtime: sessions per user; each turn answers from a script."""

    def __init__(self):
        self.sessions: dict[str, dict] = {}
        self.turns: list[tuple[str, str, object]] = []
        self.next_events: list[dict] = []

    async def create_session(self, user_id, email, surface):
        sid = f"s{len(self.sessions) + 1}"
        self.sessions[sid] = {
            "user": user_id,
            "state": {"sdlc_user_email": email, "sdlc_surface": surface},
            "events": [],
        }
        return sid

    async def get_session(self, user_id, session_id):
        found = self.sessions.get(session_id)
        return found if found and found["user"] == user_id else None

    async def stream(self, user_id, session_id, message):
        assert self.sessions[session_id]["user"] == user_id
        self.turns.append((user_id, session_id, message))
        if isinstance(message, dict):
            self.sessions[session_id]["events"].append({"author": "user", "content": message})
        events, self.next_events = self.next_events or [text("noted")], []
        for event in events:
            self.sessions[session_id]["events"].append(event)
            yield event


def text(value: str) -> dict:
    return {"author": "user_agent", "content": {"role": "model", "parts": [{"text": value}]}}


def asks(message: str, kind: str = "review_findings", **payload) -> dict:
    call = {
        "id": "q-1",
        "name": "adk_request_input",
        "args": {"message": message, "payload": {"kind": kind, **payload}},
    }
    return {"author": "features_and_stories", "content": {"role": "model", "parts": [{"function_call": call}]}}


@pytest.fixture
def router(tmp_path):
    source = DirSource(tmp_path / "config")
    doc = make_bundle("test", CONFIG)
    source.write(f"bundles/{doc['version']}.json", json.dumps(doc).encode())
    source.write("active.json", json.dumps(make_pointer(doc["version"], "tester", None)).encode())
    config = ConfigStore(source, "test", 0)
    config.load()
    settings = Settings(
        env="test",
        config_source=str(tmp_path / "config"),
        public_url="https://router.example.test",
        agent_url="https://engine.example.test",
        store_dir=tmp_path / "store",
        sdlc_ui_url="https://ui.example.test",
    )
    engine = FakeEngine()
    app = create_app(
        settings,
        config=config,
        tokens=GoogleTokens(introspect=introspect, clock=lambda: NOW),
        objects=DirObjects(tmp_path / "store", "a2a"),
        engine=engine,
    )
    with TestClient(app) as client:
        yield client, engine, tmp_path / "store"


def send(client, token, text_, context_id=None, task_id=None, request_id=1):
    """A v0.3 `message/send`, as Gemini Enterprise sends it."""
    message = {
        "kind": "message",
        "role": "user",
        "messageId": f"m{request_id}",
        "parts": [{"kind": "text", "text": text_}],
    }
    if context_id:
        message["contextId"] = context_id
    if task_id:
        message["taskId"] = task_id
    body = {"jsonrpc": "2.0", "id": request_id, "method": "message/send", "params": {"message": message}}
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post("/", json=body, headers=headers)


def result(response) -> dict:
    assert response.status_code == 200, response.text
    body = response.json()
    assert "result" in body, body
    return body["result"]


def status_text(task: dict) -> str:
    return " ".join(p.get("text", "") for p in (task["status"].get("message") or {}).get("parts") or [])


def test_the_agent_card_is_public_and_names_both_protocol_versions(router):
    client, *_ = router
    card = client.get("/.well-known/agent-card.json").json()
    versions = {i["protocolVersion"] for i in card["supportedInterfaces"]}
    assert versions == {"1.0", "0.3"} and card["url"] == "https://router.example.test/"
    assert card["capabilities"]["streaming"] is True and "chat" in {s["id"] for s in card["skills"]}
    assert client.get("/healthz").json()["service"] == SERVICE


@pytest.mark.parametrize(
    ("token", "reason"),
    [
        (None, "no_token"),
        ("forged", "invalid_token"),
        ("ada-other-app", "undeclared_client"),  # issued to an app that is not a declared surface's client
        ("ada-ui-client", "not_an_a2a_surface"),  # a declared client, but not of an A2A surface
        ("mallory-ge", "wrong_domain"),
    ],
)
def test_only_a_user_of_a_declared_a2a_client_gets_in(router, token, reason, caplog):
    client, engine, _ = router
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        response = send(client, token, "hello")
    assert response.status_code == 401 and not engine.sessions and not engine.turns
    assert [getattr(r, "reason", None) for r in caplog.records if r.getMessage() == "auth.denied"] == [reason]
    assert "Bearer" not in json.dumps([r.__dict__ for r in caplog.records], default=str)


def test_a_conversation_is_one_session_of_the_user_with_its_surface(router, caplog):
    client, engine, _ = router
    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER):
        first = result(send(client, "ada-ge", "what is FR-SURF-002?"))
    assert first["status"]["state"] == "completed" and status_text(first) == "noted"
    (session,) = engine.sessions.values()
    assert session["user"] == "1001" and session["state"] == {
        "sdlc_user_email": "ada@example.test",
        "sdlc_surface": "gemini_enterprise",
    }
    second = result(send(client, "ada-ge", "and FR-SURF-003?", context_id=first["contextId"], request_id=2))
    assert len(engine.sessions) == 1 and second["contextId"] == first["contextId"]
    assert [t[2] for t in engine.turns] == ["what is FR-SURF-002?", "and FR-SURF-003?"]
    logged = json.dumps([r.__dict__ for r in caplog.records], default=str)
    assert "ada-ge" not in logged and "FR-SURF-002" not in logged  # neither the token nor the message


def test_another_users_conversation_is_not_continued(router):
    client, engine, _ = router
    ada = result(send(client, "ada-ge", "hello"))
    grace = result(send(client, "grace-ge", "hello", context_id=ada["contextId"], request_id=2))
    assert grace["status"]["state"] == "completed"
    assert {s["user"] for s in engine.sessions.values()} == {"1001", "1002"} and len(engine.sessions) == 2


def test_a_workflow_question_becomes_input_required_and_the_reply_answers_it(router, tmp_path):
    client, engine, store = router
    finding = {"id": "F1", "severity": "major", "location": "Stories", "problem": "No refund limit."}
    engine.next_events = [asks("Review round 1: 1 findings.", findings=[finding])]
    waiting = result(send(client, "ada-ge", "draft refunds"))
    assert waiting["status"]["state"] == "input-required"
    question = status_text(waiting)
    assert "F1 (major, Stories): No refund limit." in question and "Reply with the IDs" in question
    assert list((store / "a2a" / "tasks" / "1001").iterdir())  # kept for any instance, under the user
    engine.next_events = [text("Drafted the feature.")]
    done = result(send(client, "ada-ge", "all", context_id=waiting["contextId"], task_id=waiting["id"], request_id=2))
    assert done["status"]["state"] == "completed" and status_text(done) == "Drafted the feature."
    resumed = engine.turns[-1][2]
    assert resumed["parts"][0]["function_response"] == {
        "id": "q-1",
        "name": "adk_request_input",
        "response": {"result": "all"},
    }


def test_another_user_cannot_answer_or_read_a_task(router):
    client, engine, _ = router
    engine.next_events = [asks("Approve?", kind="team_scope")]
    waiting = result(send(client, "ada-ge", "go"))
    other = send(client, "grace-ge", "yes", context_id=waiting["contextId"], task_id=waiting["id"], request_id=2)
    assert "error" in other.json() and engine.turns[-1][0] == "1001"
    body = {"jsonrpc": "2.0", "id": 3, "method": "tasks/get", "params": {"id": waiting["id"]}}
    found = client.post("/", json=body, headers={"Authorization": "Bearer grace-ge"}).json()
    assert "error" in found


def test_an_a2a_1_0_client_is_served_on_the_same_endpoint(router):
    client, engine, _ = router
    message = {"messageId": "m1", "role": "ROLE_USER", "parts": [{"text": "hello"}]}
    body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": message}}
    response = client.post("/", json=body, headers={"Authorization": "Bearer ada-ge", "A2A-Version": "1.0"})
    assert response.status_code == 200, response.text
    task = response.json()["result"]["task"]
    assert task["status"]["state"] == "TASK_STATE_COMPLETED" and engine.turns[-1][2] == "hello"
