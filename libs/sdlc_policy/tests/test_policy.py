import pytest
from sdlc_directory import Memberships
from sdlc_policy import DEFAULT_DENY, NotATeamMember, RateLimiter, effective_policy, system_policy

CONFIG = {
    "tool_groups": {
        "identity": {"tools": ["whoami"]},
        "artifacts": {"tools": ["artifact_list", "artifact_save"]},
        "release": {"tools": ["release_cut"]},
        "experiments": {"tools": ["try_new_thing"]},
        "orphan": {"tools": ["never_granted"]},
    },
    "surfaces": {
        "sdlc_ui": {"tool_groups": ["identity", "artifacts", "release", "experiments", "orphan"]},
        "gemini_enterprise": {"tool_groups": ["identity"]},
    },
    "grants": [
        {"id": "basics", "tool_groups": ["identity", "artifacts"], "to": {"everyone": True}},
        {"id": "payments-leads-release", "tool_groups": ["release"], "to": {"teams": ["payments:lead"]}},
        {"id": "early", "tool_groups": ["experiments"], "to": {"user_groups": ["early-adopters"]}},
    ],
    "rate_limits": {
        "tool_calls": {
            "per_user_per_minute": 2,
            "per_team_per_minute": 3,
            "overrides": [{"id": "early", "to": {"user_groups": ["early-adopters"]}, "per_user_per_minute": 5}],
        }
    },
}
LEAD = Memberships({"payments": frozenset({"member", "lead"})}, frozenset({"early-adopters"}))
MEMBER = Memberships({"payments": frozenset({"member"})})
NOBODY = Memberships()


def policy(memberships, surface="sdlc_ui", team=None):
    return effective_policy(CONFIG, "v1", surface, memberships, team)


def test_everyone_gets_the_basics_and_nothing_ungranted():
    p = policy(NOBODY)
    assert set(p.tools) == {"whoami", "artifact_list", "artifact_save"}
    denied = p.authorize("never_granted")
    assert not denied.allowed and denied.rule == DEFAULT_DENY


def test_team_role_and_user_group_grants():
    assert "release_cut" in policy(LEAD).tools
    assert "release_cut" not in policy(MEMBER).tools
    assert "try_new_thing" in policy(LEAD).tools


def test_decision_names_the_rule():
    decision = policy(LEAD).authorize("release_cut")
    assert decision.allowed
    assert decision.rule == "grant:payments-leads-release/tool_group:release/surface:sdlc_ui"


def test_surface_narrows_what_the_user_may_use():
    p = policy(LEAD, surface="gemini_enterprise")
    assert set(p.tools) == {"whoami"}
    assert not p.authorize("artifact_save").allowed


def test_undeclared_surface_gets_nothing():
    assert policy(LEAD, surface="unknown").tools == {}


def test_team_run_is_the_intersection_with_the_teams_grants():
    p = policy(LEAD, team="payments")
    assert "release_cut" in p.tools  # granted to the team (its lead role) and to the starter
    assert "try_new_thing" not in p.tools  # the starter's own user-group grant does not reach the team run
    assert "whoami" in p.tools  # everyone's grant


def test_team_run_for_a_team_the_user_is_not_in():
    with pytest.raises(NotATeamMember):
        policy(NOBODY, team="payments")


SOURCES = {
    **CONFIG,
    "teams": {"payments": {}, "platform": {}},
    "sources": {"handbook": {}, "payments-repo": {}, "platform-repo": {}, "labs": {}, "retired": {}},
    "grants": [
        *CONFIG["grants"],
        {"id": "all-handbook", "sources": ["handbook"], "to": {"everyone": True}},
        {"id": "payments-code", "sources": ["payments-repo"], "to": {"teams": ["payments"]}},
        {"id": "platform-code", "sources": ["platform-repo"], "to": {"teams": ["platform"]}},
        {"id": "labs", "sources": ["labs"], "to": {"user_groups": ["early-adopters"]}},
        {"id": "gone", "sources": ["undeclared"], "to": {"everyone": True}},
    ],
}
BOTH_TEAMS = Memberships({"payments": frozenset({"member"}), "platform": frozenset({"member"})})


def test_readable_sources_in_own_runs_are_everything_granted_to_the_user():
    p = effective_policy(SOURCES, "v1", "sdlc_ui", LEAD)
    assert set(p.sources) == {"handbook", "payments-repo", "labs"}
    assert p.sources["payments-repo"] == "grant:payments-code/tag:source:payments-repo"  # a bundle before DEC-0022
    assert set(effective_policy(SOURCES, "v1", "sdlc_ui", BOTH_TEAMS).sources) == {
        "handbook",
        "payments-repo",
        "platform-repo",
    }
    assert set(effective_policy(SOURCES, "v1", "sdlc_ui", NOBODY).sources) == {"handbook"}


def test_a_team_run_reads_only_its_teams_and_everyones_sources():
    assert set(effective_policy(SOURCES, "v1", "sdlc_ui", BOTH_TEAMS, "payments").sources) == {
        "handbook",
        "payments-repo",
    }
    assert set(effective_policy(SOURCES, "v1", "sdlc_ui", LEAD, "payments").sources) == {"handbook", "payments-repo"}


def test_rate_limit_per_user_with_overrides():
    now = [0.0]
    limiter = RateLimiter(clock=lambda: now[0])
    assert [limiter.check(CONFIG, "u1", MEMBER, None).allowed for _ in range(3)] == [True, True, False]
    refused = limiter.check(CONFIG, "u1", MEMBER, None)
    assert refused.reason == "rate_limited" and refused.rule == "rate_limits.tool_calls"
    assert sum(limiter.check(CONFIG, "u2", LEAD, None).allowed for _ in range(6)) == 5
    now[0] = 61
    assert limiter.check(CONFIG, "u1", MEMBER, None).allowed


def test_rate_limit_per_team():
    limiter = RateLimiter(clock=lambda: 0.0)
    results = [limiter.check(CONFIG, f"user{i}", MEMBER, "payments").allowed for i in range(4)]
    assert results == [True, True, True, False]


def test_the_system_identity_gets_only_what_system_gives_it_on_system_surfaces_for_its_teams():
    config = {
        **CONFIG,
        "tool_groups": {**CONFIG["tool_groups"], "ci_write": {"tools": ["plan_open_pull_request"]}},
        "surfaces": {
            **CONFIG["surfaces"],
            "event_agents": {"system": True, "tool_groups": ["identity", "ci_write"]},
        },
        "sources": {"spec": {}, "code": {}},
        "system": {"tool_groups": ["ci_write", "release"], "sources": ["code", "ghost"], "teams": ["payments"]},
    }
    p = system_policy(config, "v1", "event_agents", "payments")
    # identity is given to everyone, but everyone means users; release is not on the system surface
    assert set(p.tools) == {"plan_open_pull_request"} and set(p.sources) == {"code"}
    assert p.authorize("plan_open_pull_request").rule == "grant:system/tool_group:ci_write/surface:event_agents"
    assert system_policy(config, "v1", "sdlc_ui", "payments").tools == {}  # not a system surface
    with pytest.raises(NotATeamMember):
        system_policy(config, "v1", "event_agents", "platform")  # not one of its teams
    assert effective_policy(config, "v1", "event_agents", LEAD).tools == {}  # users never act there


def test_an_origin_surface_narrows_and_never_widens():
    """DEC-0017: a session the A2A router started names its surface; only groups on both surfaces remain."""
    narrowed = effective_policy(CONFIG, "v1", "sdlc_ui", LEAD, None, "gemini_enterprise")
    assert set(narrowed.tools) == {"whoami"} and narrowed.origin == "gemini_enterprise"
    assert narrowed.describe()["origin_surface"] == "gemini_enterprise"
    wide = effective_policy(CONFIG, "v1", "gemini_enterprise", LEAD, None, "sdlc_ui")
    assert set(wide.tools) == {"whoami"}  # the caller's own surface still bounds it
    same = effective_policy(CONFIG, "v1", "sdlc_ui", LEAD, None, "sdlc_ui")
    assert same.origin is None and "artifact_save" in same.tools
    assert not effective_policy(CONFIG, "v1", "sdlc_ui", LEAD, None, "nowhere").tools


# Knowledge tags (DEC-0022): sources carry tags; teams, roles and user groups hold them; `everyone` reaches a team's
# context only when the team lists it.
TAGGED = {
    **CONFIG,
    "teams": {"payments": {}, "platform": {}},
    "sources": {
        "handbook": {"tags": ["everyone", "source:handbook"]},
        "payments-repo": {"tags": ["payments-code", "source:payments-repo"]},
        "payments-api": {"tags": ["payments-code", "source:payments-api"]},  # one tag, two sources
        "ledger": {"tags": ["ledger", "source:ledger"]},
        "platform-repo": {"tags": ["platform-code", "source:platform-repo"]},
        "labs": {"tags": ["labs", "source:labs"]},
        "legacy-open": {"tags": ["source:legacy-open"]},  # was `everyone: true`
    },
    "grants": [
        *CONFIG["grants"],
        {"id": "everyone", "knowledge_tags": ["everyone", "source:legacy-open"], "to": {"everyone": True}},
        {"id": "team:payments", "knowledge_tags": ["payments-code"], "to": {"teams": ["payments"]}},
        {"id": "team:payments:lead", "knowledge_tags": ["ledger"], "to": {"teams": ["payments:lead"]}},
        {"id": "team:platform", "knowledge_tags": ["everyone", "platform-code"], "to": {"teams": ["platform"]}},
        {"id": "user_group:early-adopters", "knowledge_tags": ["labs"], "to": {"user_groups": ["early-adopters"]}},
    ],
    "system": {"teams": ["payments"], "tool_groups": [], "knowledge_tags": ["payments-code"]},
}


def tagged(memberships, team=None):
    return effective_policy(TAGGED, "v1", "sdlc_ui", memberships, team)


def test_broad_context_reads_everyone_and_every_held_tag():
    p = tagged(LEAD)
    assert set(p.knowledge_tags) == {"everyone", "source:legacy-open", "payments-code", "ledger", "labs"}
    assert set(p.sources) == {"handbook", "legacy-open", "payments-repo", "payments-api", "ledger", "labs"}
    assert p.sources["payments-api"] == "grant:team:payments/tag:payments-code"
    assert set(tagged(NOBODY).sources) == {"handbook", "legacy-open"}


def test_a_team_context_reads_its_tags_and_everyone_only_when_listed():
    payments = tagged(LEAD, "payments")
    assert set(payments.knowledge_tags) == {"payments-code", "ledger", "source:legacy-open"}
    assert set(payments.sources) == {"payments-repo", "payments-api", "ledger", "legacy-open"}  # no handbook, no labs
    assert set(tagged(MEMBER, "payments").sources) == {"payments-repo", "payments-api", "legacy-open"}  # no lead role
    platform = tagged(Memberships({"platform": frozenset({"member"})}), "platform")
    assert set(platform.sources) == {"handbook", "platform-repo", "legacy-open"}  # platform lists everyone


def test_the_policy_describes_its_tags():
    assert tagged(MEMBER).describe()["knowledge_tags"] == ["everyone", "payments-code", "source:legacy-open"]


def test_the_system_identity_reads_only_its_tags():
    p = system_policy(
        {**TAGGED, "surfaces": {"events": {"system": True, "tool_groups": []}}}, "v1", "events", "payments"
    )
    assert set(p.sources) == {"payments-repo", "payments-api"}  # never everyone's
