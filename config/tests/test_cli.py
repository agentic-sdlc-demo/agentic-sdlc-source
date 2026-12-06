import json
import shutil

import pytest
import yaml
from sdlc_config import CONFIG_DIR, compile_config
from sdlc_config.cli import main

SKILLS = CONFIG_DIR.parent / "skills"  # the global skills, beside config/ in the repository


@pytest.fixture
def config_dir(tmp_path):
    """A copy of the repository's configuration, to change in a test."""
    target = tmp_path / "config"
    shutil.copytree(
        CONFIG_DIR, target, ignore=shutil.ignore_patterns("src", "tests", "*.toml", "README.md", "local", "dev")
    )
    return target


def edit(path, change):
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(doc)
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")


def test_repository_config_validates_for_the_example_environment(capsys):
    assert main(["validate", "--env", "example"]) == 0
    assert "config ok" in capsys.readouterr().out


def test_compiled_config_lists_members_with_their_roles():
    config = compile_config(CONFIG_DIR, "example").config
    # ada leads payments, and early-adopters lists payments:lead
    assert config["members"]["ada@example.test"] == {
        "teams": {"payments": ["lead", "member"]},
        "user_groups": ["early-adopters"],
    }
    assert config["members"]["grace@example.test"]["user_groups"] == ["early-adopters"]
    assert config["identity"]["mode"] == "caller_token"
    assert config["identity"]["callers"]["sdlc_ui"] == ["sdlc-ui@example-project.iam.gserviceaccount.com"]


def test_trusted_header_is_refused_outside_local(config_dir, capsys):
    edit(config_dir / "env/example/identity.yaml", lambda d: d.update({"mode": "trusted_header"}))
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 1
    assert "only in the local environment" in capsys.readouterr().err


def test_missing_environment_warns_but_validates(config_dir, capsys):
    assert main(["validate", "--env", "nowhere", "--dir", str(config_dir)]) == 0
    assert "refuse every user" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("file", "change", "message"),
    [
        (
            "env/example/teams/payments.yaml",
            lambda d: d.update({"sources": ["ghost"]}),
            "unknown source 'ghost'",
        ),
        (
            "env/example/teams/platform.yaml",
            lambda d: d.pop("name"),
            "env/example/teams/platform.yaml: teams/platform: 'name' is a required property",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["jira"][0].update({"provider": "github"}),
            "not a Jira provider",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["repositories"].append(
                {"provider": "bitbucket_dc", "repo": "P/s", "design_path": "d"}
            ),
            "needs base_url",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["repositories"][0].update(
                {"workspace": {"test": ["t"], "lock": {"when": ["*.json"], "run": ["l"], "files": ["p-lock.json"]}}}
            ),
            "'p-lock.json' in files also matches the manifest '*.json'",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["repositories"][0].update(
                {"workspace": {"test": ["t"], "lock": {"when": ["package.json"], "run": ["l"], "files": ["../x"]}}}
            ),
            "does not match",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["jira"][1].update({"default": True}),
            "jira: more than one default (PAY, CARD)",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["repositories"][0].pop("default"),
            "repositories: mark one entry `default: true`",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["jira"][1].update({"project": "PAY"}),
            "Jira project 'PAY' is listed twice",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["confluence"][0].update({"provider": "jira_cloud"}),
            "'jira_cloud' is not a Confluence provider",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["control_repo"].update({"provider": "jira_cloud"}),
            "control_repo: 'jira_cloud' is not a repository provider",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["control_repo"].update({"repo": "example-org/payments-service"}),
            "is also a product repository",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d.update({"role_grants": {"boss": {"tool_groups": ["jira"]}}}),
            "has no role 'boss'",
        ),
        (
            "env/example/user_groups.yaml",
            lambda d: d["user_groups"]["early-adopters"].update({"teams": ["payments:boss", "nope"]}),
            "env/example/user_groups.yaml: early-adopters: teams: team 'payments' has no role 'boss'",
        ),
        (
            "env/example/user_groups.yaml",
            lambda d: d["user_groups"]["early-adopters"].update({"teams": ["nope"]}),
            "early-adopters: teams: unknown team 'nope'",
        ),
        (
            "env/example/user_groups.yaml",
            lambda d: d["user_groups"]["early-adopters"].update({"tool_groups": ["ghost"]}),
            "env/example/user_groups.yaml: early-adopters: unknown tool group 'ghost'",
        ),
        ("surfaces.yaml", lambda d: d["surfaces"]["sdlc_ui"]["tool_groups"].append("ghost"), "unknown tool group"),
        ("surfaces.yaml", lambda d: d["surfaces"]["sdlc_ui"].pop("description"), "'description' is a required"),
        ("env/example/identity.yaml", lambda d: d["callers"].update({"desktop": ["x"]}), "unknown surface 'desktop'"),
        (
            "env/example/identity.yaml",
            lambda d: d["callers"]["user_agent"].append(d["callers"]["sdlc_ui"][0]),
            "is in",
        ),
        (
            "env/example/users.yaml",
            lambda d: d["users"]["ada@example.test"]["teams"].append("payments:boss"),
            "no role",
        ),
        (
            "env/example/users.yaml",
            lambda d: d["users"]["ada@example.test"].update({"teams": ["nope"]}),
            "unknown team",
        ),
        (
            "env/example/users.yaml",
            lambda d: d["users"]["ada@example.test"].update({"user_groups": ["ghosts"]}),
            "unknown user group 'ghosts'",
        ),
        ("tool_groups.yaml", lambda d: d["tool_groups"]["identity"]["tools"].append("artifact_list"), "in both"),
        # DEC-0017: A2A surfaces and their OAuth clients
        (
            "surfaces.yaml",
            lambda d: d["surfaces"]["gemini_enterprise"].update({"system": True}),
            "gemini_enterprise: an A2A surface is used by people; it cannot be a system one",
        ),
        (
            "env/example/identity.yaml",
            lambda d: d["clients"].update({"sdlc_ui": ["111-x.apps.googleusercontent.com"]}),
            "clients: 'sdlc_ui' is not an A2A surface (a2a: true)",
        ),
        # DEC-0015: the system identity and the subscriptions
        (
            "env/example/system.yaml",
            lambda d: d["teams"].append("nope"),
            "env/example/system.yaml: unknown team 'nope'",
        ),
        (
            "env/example/system.yaml",
            lambda d: d["tool_groups"].append("control"),
            "tool group 'control' is on no system surface",
        ),
        (
            "env/example/system.yaml",
            lambda d: d["tool_groups"].remove("code_workspace"),
            "ci_implement: writes ['workspace_run'] are not tools the system identity is given",
        ),
        (
            "env/example/system.yaml",
            lambda d: d.update({"simulation": {"teams": ["platform"]}}),
            "simulation: team 'platform' is not one of the system identity's teams",
        ),
        (
            "env/example/system.yaml",
            lambda d: d["machine_users"].update({"gitlab": "bot"}),
            "machine_users: unknown provider 'gitlab'",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ci_implement"]["filters"].update({"head_branch": "^a/(?P<who>.+)$"}),
            "ci_implement: filters.head_branch: unknown run inputs ['who']",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ci_implement"]["filters"].update({"base_branch": "^main("}),
            "ci_implement: filters.base_branch: not a regular expression",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ci_implement"].update({"writes": []}),
            "should be non-empty",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ci_implement"].update({"requesters": ["nowhere"]}),
            "ci_implement: requesters: unknown surface 'nowhere'",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ci_implement"].update({"requesters": ["event_agents"]}),
            "ci_implement: requesters: 'event_agents' is a system surface",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ci_implement"].pop("requesters"),
            "ci_implement: inputs are given by a request: list the requesters",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d.update({"reviews": {"security": {"jira_min_severity": "urgent"}}}),
            "urgent",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["repositories"][0]["workspace"].pop("test"),
            "'test' is a required property",
        ),
        # DEC-0030: operations events from Google Cloud
        (
            "env/example/teams/platform.yaml",
            lambda d: d.update(
                {
                    "systems": {
                        "google_cloud": [
                            {"project": "example-payments-prod", "region": "europe-west3", "services": ["payments-api"]}
                        ]
                    }
                }
            ),
            "service 'payments-api' in example-payments-prod is also team 'payments''s",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["google_cloud"][0].update({"source_repo": "example-org/elsewhere"}),
            "source_repo 'example-org/elsewhere' is not one of the team's repositories",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: d["systems"]["google_cloud"][0].update({"services": []}),
            "should be non-empty",
        ),
        (
            "env/example/teams/payments.yaml",
            lambda d: [d["systems"]["google_cloud"][0].pop(k) for k in ("services", "jobs")],
            "is not valid under any of the given schemas",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ops_alert_triage"].update({"filters": {"repository": "any"}}),
            "ops_alert_triage: filters: a google_cloud event names its team by its service or job",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ops_alert_triage"].update({"requesters": ["user_agent"]}),
            "ops_alert_triage: requesters: a google_cloud event cannot be requested",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ci_implement"].update({"delay_minutes": 5}),
            "ci_implement: delay_minutes: only for google_cloud events",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ops_deployment_check"].update({"delay_minutes": 30}),
            "30 is greater than the maximum of 20",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ops_deployment_check"]["limits"].update({"minutes": 15}),
            "ops_deployment_check: delay_minutes and limits.minutes are together at most 25",
        ),
        (
            "subscriptions.yaml",
            lambda d: d["subscriptions"]["ci_implement"].pop("filters"),
            "ci_implement: filters.repository: which of the team's repositories the event comes from",
        ),
        (
            "env/example/system.yaml",
            lambda d: d["tool_groups"].remove("ops_write"),
            "ops_confirm: writes ['incident_jira', 'incident_record'] are not tools the system identity is given",
        ),
    ],
)
def test_invalid_configuration_fails(config_dir, file, change, message, capsys):
    edit(config_dir / file, change)
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 1
    assert message in capsys.readouterr().err


def test_broken_yaml_fails(config_dir):
    (config_dir / "env/example/teams/payments.yaml").write_text("roles: [1, 2", encoding="utf-8")
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 1


def test_publish_activate_and_roll_back(tmp_path, config_dir, capsys):
    store = tmp_path / "bundles"
    assert main(["publish", "--env", "example", "--to", str(store), "--activate", "--by", "tester"]) == 0
    first = json.loads((store / "active.json").read_text())["version"]

    edit(config_dir / "limits.yaml", lambda d: d["rate_limits"]["tool_calls"].update({"per_user_per_minute": 5}))
    assert main(["publish", "--env", "example", "--dir", str(config_dir), "--to", str(store), "--activate"]) == 0
    pointer = json.loads((store / "active.json").read_text())
    assert pointer["version"] != first and pointer["previous"] == first

    assert main(["activate", "--env", "example", "--to", str(store), "--version", first, "--by", "tester"]) == 0
    assert json.loads((store / "active.json").read_text())["version"] == first
    assert len(list((store / "activations").iterdir())) == 3
    assert '"event": "config.activate"' in capsys.readouterr().out


def test_activate_refuses_a_bundle_of_another_environment(tmp_path, config_dir):
    store = tmp_path / "bundles"
    assert main(["publish", "--env", "example", "--to", str(store)]) == 0
    version = next((store / "bundles").iterdir()).stem
    assert main(["activate", "--env", "dev", "--to", str(store), "--version", version]) == 1
    assert not (store / "active.json").exists()


def test_environment_teams_add_systems_to_shared_teams():
    config = compile_config(CONFIG_DIR, "example").config
    assert {k: v for k, v in config["teams"]["payments"].items() if k != "context"} == {
        "name": "Payments",
        "description": "Payment services.",
        "roles": ["member", "lead"],
        "knowledge_tags": ["payments-code", "everyone"],
        "role_grants": {"lead": {"knowledge_tags": ["ledger"]}},
        "reviews": {
            "security": {"jira_min_severity": "major"},
            "quality": {"jira_min_severity": "major", "max_minor_comments": 5},
        },
    }
    systems = config["team_systems"]["payments"]
    assert [(j["project"], j["default"]) for j in systems["jira"]] == [("PAY", True), ("CARD", False)]
    assert (systems["jira"][0]["epic_type"], systems["jira"][0]["feature_type"], systems["jira"][0]["story_type"]) == (
        "Epic",
        "Story",
        "Sub-task",
    )
    assert systems["confluence"][0]["default"] is True  # the only entry
    assert [r["default"] for r in systems["repositories"]] == [True, False]
    assert systems["control_repo"] == {
        "provider": "github",
        "repo": "example-org/payments-sdlc-control",
        "branch": "main",
        "system_accounts": ["example-sdlc-bot"],  # the machine user never approves (DEC-0015)
    }
    assert "platform" not in config["team_systems"]


def test_grants_compile_from_teams_user_groups_and_everyone(config_dir):
    edit(
        config_dir / "env/example/teams/payments.yaml",
        lambda d: d.update({"sources": ["platform-spec"], "role_grants": {"lead": {"tool_groups": ["jira"]}}}),
    )
    edit(
        config_dir / "env/example/user_groups.yaml",
        lambda d: d["user_groups"]["early-adopters"].update({"tool_groups": ["jira"]}),
    )
    grants = {g["id"]: g for g in compile_config(config_dir, "example").config["grants"]}
    assert grants["everyone"]["to"] == {"everyone": True}
    assert "knowledge" in grants["everyone"]["tool_groups"] and grants["everyone"]["knowledge_tags"] == ["everyone"]
    assert grants["team:payments"] == {  # its knowledge tags, and the deprecated source as its own tag (DEC-0022)
        "id": "team:payments",
        "knowledge_tags": ["everyone", "payments-code", "source:platform-spec"],
        "to": {"teams": ["payments"]},
    }
    assert grants["team:payments:lead"]["to"] == {"teams": ["payments:lead"]}
    assert grants["user_group:early-adopters"]["to"] == {"user_groups": ["early-adopters"]}
    assert "team:platform" not in grants  # given nothing


def test_an_old_systems_file_is_refused(config_dir, capsys):
    (config_dir / "env/example/systems.yaml").write_text("teams: {}\n", encoding="utf-8")
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 1
    assert "moved to `systems` in env/example/teams.yaml" in capsys.readouterr().err


def test_teams_user_groups_and_sources_belong_to_the_environment(config_dir, capsys):
    nowhere = compile_config(config_dir, "nowhere")
    assert nowhere.ok and not (nowhere.config["teams"] or nowhere.config["user_groups"] or nowhere.config["sources"])
    for kind in ("teams", "user_groups", "sources"):
        (config_dir / f"{kind}.yaml").write_text(f"{kind}: {{}}\n", encoding="utf-8")
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 1
    err = capsys.readouterr().err
    assert all(f"move it to env/example/{kind}.yaml" in err for kind in ("teams", "user_groups", "sources"))


def test_teams_and_sources_can_be_one_file_each_next_to_a_list(config_dir, capsys):
    env = config_dir / "env/example"
    (env / "teams.yaml").write_text(
        yaml.safe_dump({"teams": {"risk": {"name": "Risk", "description": "Risk.", "roles": ["member"]}}}),
        encoding="utf-8",
    )
    (env / "sources/risk-docs.yml").write_text(
        yaml.safe_dump(
            {
                "name": "Risk docs",
                "description": "-",
                "kind": "folder",
                "location": "risk",
                "classification": "internal",
            }
        ),
        encoding="utf-8",
    )
    (env / "teams/README.md").write_text("not configuration", encoding="utf-8")
    config = compile_config(config_dir, "example").config
    assert set(config["teams"]) == {"payments", "platform", "risk"}
    assert config["team_systems"]["payments"]["control_repo"]["repo"] == "example-org/payments-sdlc-control"
    assert set(config["sources"]) == {"platform-spec", "platform-wiki", "payments-code", "ledger-docs", "risk-docs"}

    (env / "teams/risk.yaml").write_text(
        yaml.safe_dump({"name": "Risk", "description": "Risk.", "roles": ["member"]}), encoding="utf-8"
    )
    (env / "teams/Bad Name.yaml").write_text(
        yaml.safe_dump({"name": "Bad", "description": "-", "roles": ["member"]}), encoding="utf-8"
    )
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 1
    err = capsys.readouterr().err
    assert "env/example/teams/risk.yaml: 'risk' is also defined in env/example/teams.yaml" in err
    assert "env/example/teams/Bad Name.yaml" in err


def test_a_user_group_takes_in_the_members_of_the_teams_it_lists(config_dir):
    edit(
        config_dir / "env/example/user_groups.yaml",
        lambda d: d["user_groups"]["early-adopters"].update(teams=["platform"]),
    )
    members = compile_config(config_dir, "example").config["members"]
    assert members["grace@example.test"]["user_groups"] == ["early-adopters"]  # listed and via platform: once
    assert members["ada@example.test"]["user_groups"] == []  # payments is not listed any more
    edit(
        config_dir / "env/example/user_groups.yaml",
        lambda d: d["user_groups"]["early-adopters"].update(teams=["payments"]),
    )
    members = compile_config(config_dir, "example").config["members"]
    assert members["ada@example.test"]["user_groups"] == ["early-adopters"]  # any role of the team


def test_any_control_repository_name_is_accepted_but_not_shared(config_dir, capsys):
    edit(
        config_dir / "env/example/teams/payments.yaml",
        lambda d: d["systems"]["control_repo"].update(repo="example-org/sdlc-control"),
    )
    assert compile_config(config_dir, "example").ok
    edit(
        config_dir / "env/example/teams/platform.yaml",
        lambda d: d.update(systems={"control_repo": {"provider": "github", "repo": "Example-Org/sdlc-control"}}),
    )
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 1
    assert "is also team 'payments''s" in capsys.readouterr().err


def test_a_git_sources_sign_in_needs_a_credential_and_bearer_has_no_username(config_dir, capsys):
    path = config_dir / "env/example/sources/ledger-docs.yaml"
    source = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert source["credential_scheme"] == "bearer" and compile_config(config_dir, "example").ok
    path.write_text(yaml.safe_dump(source | {"credential_username": "svc"}), encoding="utf-8")
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 1
    assert "ledger-docs: a bearer credential has no username" in capsys.readouterr().err
    bare = {k: v for k, v in source.items() if k != "credential"}
    path.write_text(yaml.safe_dump(bare), encoding="utf-8")
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 1
    assert "ledger-docs: credential_scheme without a credential" in capsys.readouterr().err


def test_the_system_identity_and_subscriptions_compile(config_dir, capsys):
    config = compile_config(config_dir, "example").config
    assert config["system"]["teams"] == ["payments"] and config["system"]["machine_users"] == {
        "github": "example-sdlc-bot",
        "jira_cloud": "sdlc-bot@example.com",
    }
    implement = config["subscriptions"]["ci_implement"]
    assert implement["requesters"] == ["user_agent"] and implement["inputs"] == ["repo", "feedback", "revision"]
    review = config["subscriptions"]["ci_security_review"]
    assert review["event"]["action"] == ["opened", "synchronize", "reopened"]
    assert review["filters"]["repository"] == "any"
    assert implement["enabled"] is True and implement["agent"] == "ci_workflow_agent"
    assert implement["filters"]["merged"] is True and implement["filters"]["base_branch"] == "^main$"
    assert config["team_systems"]["payments"]["repositories"][0]["workspace"]["test"] == ["pytest -q"]
    assert config["surfaces"]["event_agents"]["system"] is True
    (config_dir / "env/example/system.yaml").unlink()  # no system identity: no unattended runs, one warning
    assert main(["validate", "--env", "example", "--dir", str(config_dir)]) == 0
    err = capsys.readouterr().err
    assert "no event starts an unattended run" in err and "ci_write" not in err


def test_operations_declarations_compile(config_dir):
    """DEC-0030: a team's Google Cloud services and jobs, its Jira issue types, and operations_agent's subscriptions,
    on, with the system identity given their tools."""
    edit(
        config_dir / "env/example/teams/payments.yaml",
        lambda d: d["systems"]["jira"][1].update({"issue_types": {"bug": "Defect"}}),
    )
    config = compile_config(config_dir, "example").config
    systems = config["team_systems"]["payments"]
    assert systems["google_cloud"] == [
        {
            "project": "example-payments-prod",
            "region": "europe-west3",
            "services": ["payments-api", "payments-worker"],
            "jobs": ["payments-settlement"],
            "source_repo": "example-org/payments-service",
        }
    ]
    assert systems["jira"][0]["issue_types"] == {"incident": "Task", "bug": "Bug"}
    assert systems["jira"][1]["issue_types"] == {"incident": "Task", "bug": "Defect"}
    assert config["team_systems"]["payments"]["repositories"]  # unchanged
    ops = {k: v for k, v in config["subscriptions"].items() if v["agent"] == "operations_agent"}
    assert sorted(ops) == [
        "ops_alert_closed",
        "ops_alert_triage",
        "ops_confirm",
        "ops_deployment_check",
        "ops_deployment_failed",
        "ops_job_failure",
    ]
    assert all(v["enabled"] for v in ops.values())
    assert all("incident_record" in v["writes"] for k, v in ops.items() if k != "ops_confirm")
    assert ops["ops_deployment_check"]["delay_minutes"] == 15
    assert ops["ops_confirm"]["requesters"] == ["user_agent"]
    assert "filters" not in ops["ops_alert_triage"]


# Knowledge tags (DEC-0022)


def test_sources_compile_with_their_tags_and_their_own(config_dir):
    sources = compile_config(config_dir, "example").config["sources"]
    assert sources["platform-spec"]["tags"] == ["everyone", "platform-docs", "source:platform-spec"]
    assert sources["ledger-docs"]["tags"] == ["ledger", "source:ledger-docs"]
    system = compile_config(config_dir, "example").config["system"]
    assert system["knowledge_tags"] == ["payments-code", "platform-docs"]


def test_the_example_uses_tags_only(config_dir):
    compiled = compile_config(config_dir, "example")
    assert compiled.ok and not [w for w in compiled.warnings if "deprecated" in w or "readable by no one" in w]


def test_deprecated_ways_of_giving_sources_still_compile_and_warn(config_dir):
    edit(config_dir / "env/example/sources/payments-code.yaml", lambda d: d.update({"everyone": True}))
    edit(
        config_dir / "env/example/user_groups.yaml",
        lambda d: d["user_groups"]["early-adopters"].update({"sources": ["ledger-docs"]}),
    )
    edit(config_dir / "env/example/system.yaml", lambda d: d.update({"sources": ["ledger-docs"]}))
    compiled = compile_config(config_dir, "example")
    assert compiled.ok
    grants = {g["id"]: g for g in compiled.config["grants"]}
    assert grants["everyone"]["knowledge_tags"] == ["everyone", "source:payments-code"]
    assert grants["user_group:early-adopters"]["knowledge_tags"] == ["source:ledger-docs"]
    assert "source:ledger-docs" in compiled.config["system"]["knowledge_tags"]
    deprecated = [w for w in compiled.warnings if "deprecated" in w]
    assert len(deprecated) == 3 and any("payments-code: `everyone: true` is deprecated" in w for w in deprecated)


def test_a_listed_source_that_does_not_exist_is_refused(config_dir):
    edit(config_dir / "env/example/teams/payments.yaml", lambda d: d.update({"sources": ["nowhere"]}))
    compiled = compile_config(config_dir, "example")
    assert any("unknown source 'nowhere'" in p for p in compiled.problems)


def test_tags_that_give_nothing_and_sources_no_one_reads_are_warned_about(config_dir):
    edit(config_dir / "env/example/teams/platform.yaml", lambda d: d.update({"knowledge_tags": ["typo-tag"]}))
    edit(config_dir / "env/example/sources/ledger-docs.yaml", lambda d: d.update({"tags": ["archive"]}))
    warnings = compile_config(config_dir, "example").warnings
    assert any("knowledge tag 'typo-tag' is on no source" in w for w in warnings)
    assert any("knowledge tag 'ledger' is on no source" in w for w in warnings)  # the lead role's tag
    assert any("source 'ledger-docs': none of its tags is held" in w for w in warnings)


@pytest.mark.parametrize("tag", ["Bad", "source:x", "two words", "-x"])
def test_tag_names_are_checked(config_dir, tag):
    edit(config_dir / "env/example/teams/platform.yaml", lambda d: d.update({"knowledge_tags": [tag]}))
    assert not compile_config(config_dir, "example").ok


# A team's context (DEC-0020, DEC-0023)

TEAM = "env/example/teams/payments"


def team_file(config_dir, path, text):
    target = config_dir / TEAM / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def test_the_example_payments_context_compiles(config_dir):
    context = compile_config(config_dir, "example", SKILLS).config["teams"]["payments"]["context"]
    assert context["instructions"].startswith("Payments builds and runs")
    assert set(context["extensions"]) == {"design-specification", "review-security-code"}
    assert set(context["templates"]) == {"feature", "design", "plan"}
    skill = context["skills"]["payments-pci-review"]
    assert skill["description"].startswith("Check a payments design") and skill["tools"] == []
    assert list(skill["files"]) == ["SKILL.md"]
    assert "context" not in compile_config(config_dir, "example", SKILLS).config["teams"]["platform"]


@pytest.mark.parametrize(
    ("path", "text", "problem"),
    [
        ("skills/no-such-skill.md", "x", "names no global skill"),
        ("skills/knowledge-lookup.md", "x", "cannot be extended by a team"),
        ("templates/feature.md", "# Feature\n## Jira\n## Sources\n", "User stories"),
        ("templates/design.md", "## Story coverage\n## Sources\n", "Knowledge tags"),
        ("templates/budget.md", "x", "templates are feature.md, design.md and plan.md"),
        ("notes.txt", "x", "not part of a team's context"),
        ("instructions.md", "x" * 40_000, "larger than 32 KiB"),
        ("skills/pci-review/SKILL.md", "---\nname: pci-review\ndescription: d\n---\n", "named payments-<words>"),
        ("skills/payments-x/SKILL.md", "---\nname: payments-y\ndescription: d\n---\n", "front matter needs"),
        ("skills/payments-x/run.py", "print(1)", "no scripts"),
        (
            "skills/payments-x/SKILL.md",
            "---\nname: payments-x\ndescription: d\nmetadata:\n  adk_additional_tools: [workspace_run]\n---\n",
            "'workspace_run' is not in a tool group the team is given",
        ),
    ],
)
def test_a_team_context_is_checked(config_dir, path, text, problem):
    team_file(config_dir, path, text)
    compiled = compile_config(config_dir, "example", SKILLS)
    assert any(problem in p for p in compiled.problems), compiled.problems


def test_a_team_skill_may_list_the_teams_tools_and_carry_reference_files(config_dir):
    skill = "---\nname: payments-x\ndescription: d\nmetadata:\n  adk_additional_tools: [jira_search]\n---\nBody\n"
    team_file(config_dir, "skills/payments-x/SKILL.md", skill)
    team_file(config_dir, "skills/payments-x/references/checklist.md", "- item\n")
    compiled = compile_config(config_dir, "example", SKILLS)
    assert compiled.ok, compiled.problems
    found = compiled.config["teams"]["payments"]["context"]["skills"]["payments-x"]
    assert found["tools"] == ["jira_search"] and set(found["files"]) == {"SKILL.md", "references/checklist.md"}


def test_a_folder_for_no_team_is_refused(config_dir):
    (config_dir / "env/example/teams/nobody").mkdir()
    assert any("no team 'nobody'" in p for p in compile_config(config_dir, "example", SKILLS).problems)


def test_without_the_global_skills_extensions_are_not_checked_but_warned(config_dir):
    compiled = compile_config(config_dir, "example", config_dir / "no-skills-here")
    assert compiled.ok and any("names of extended global skills are not checked" in w for w in compiled.warnings)
