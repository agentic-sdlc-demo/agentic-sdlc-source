import pytest
import yaml
from sdlc_connectors import Change, ConnectorError, OpenPullRequest, PullRequest
from sdlc_control import (
    ControlError,
    ControlRepository,
    branch_parts,
    commit_approved,
    feature_branch,
    front_matter,
    links_path,
    open_feature,
    open_implementation,
    path_of,
    plan_kind,
    require_merged,
    tagged,
    targets,
    with_front_matter,
    without_front_matter,
)

ID = "F-20261126-refunds"
BRANCH = f"agentic-sdlc/feature/{ID}"


class FakeRepo:
    """Branches of files, the last change per (branch, path), and pull requests."""

    def __init__(self):
        self.files: dict[tuple[str, str], str] = {}
        self.changes: dict[tuple[str, str], Change] = {}
        self.prs: list[OpenPullRequest] = []
        self.created: list[dict] = []
        self.heads = {"main"}

    def branches(self, prefix):
        return sorted(b for b in self.heads if b.startswith(prefix))

    def create_branch(self, name, start):
        if name in self.heads:
            return False
        self.heads.add(name)
        for (branch, path), text in list(self.files.items()):
            if branch == start:
                self.files[(name, path)] = text
        return True

    def read_file(self, path, ref=None):
        try:
            return self.files[(ref, path)]
        except KeyError:
            raise ConnectorError("not_found", path) from None

    def last_change(self, path, ref):
        return self.changes.get((ref, path))

    def commit_file(self, path, text, branch, message):
        assert branch != "main", "nothing is written to main"
        self.files[(branch, path)] = text
        self.changes[(branch, path)] = Change(commit=f"c{len(self.changes)}")
        return f"c{len(self.changes)}"

    def open_pull_requests(self):
        return self.prs

    def create_pull_request(self, branch, base, title, body):
        number = 10 + len(self.created)
        self.created.append({"branch": branch, "base": base, "title": title, "body": body})
        self.prs.append(OpenPullRequest(number, title, f"https://x/{number}", branch))
        return PullRequest(number, f"https://x/{number}", branch)

    def merge(self, branch, path, text, by, number=7):
        self.files[(branch, path)] = text
        self.changes[(branch, path)] = Change(commit="m1", pull_request=number, merged_by=by, url=f"https://x/{number}")


@pytest.fixture
def repo():
    r = FakeRepo()
    r.heads.add(feature_branch(ID))
    return r


def test_layout_names_and_titles():
    assert path_of(ID, "design") == f"features/{ID}/design.md" and links_path(ID) == f"features/{ID}/links.yaml"
    assert feature_branch(ID) == BRANCH
    assert plan_kind("org/app-source") == "plan-app-source"
    with pytest.raises(ValueError):
        plan_kind("org/../x y")
    assert tagged("Refunds  for cards") == "[agentic-sdlc] Refunds for cards"
    assert tagged("[agentic-sdlc] Refunds") == "[agentic-sdlc] Refunds"  # never tagged twice
    text = with_front_matter("# Body\n", {"control_id": ID, "approved_by": "ada"})
    assert front_matter(text)["approved_by"] == "ada" and without_front_matter(text) == "# Body\n"
    assert front_matter("no front matter") == {}


def test_branches_name_their_feature():
    assert branch_parts(BRANCH) == {"control_id": ID}
    assert branch_parts(f"feature/{ID}") == {} and branch_parts(f"sdlc/{ID}/design-a1") == {}
    assert branch_parts(f"{BRANCH}/more") == {}


def test_an_artifact_is_approved_in_chat_on_the_branch_and_merged_only_by_a_person(repo):
    control = ControlRepository(repo, by="ada@example.test", system_accounts=["SDLC-Bot"])
    assert control.home(ID) == BRANCH
    assert control.approval(ID, "design")["published"] is False
    commit_approved(control, ID, "design", "---\napproved_by: someone-else\n---\n# D", {"team": "t"})
    found = control.approval(ID, "design")
    assert found["approved"] is True and found["approved_in"] == "chat" and found["merged"] is False
    assert found["approved_by"] == "ada@example.test"  # the server's front matter, never the model's
    repo.commit_file(path_of(ID, "design"), "# D, no approval", BRANCH, "")
    assert control.approval(ID, "design")["approved"] is False
    repo.merge("main", path_of(ID, "design"), "# D", by="sdlc-bot")
    assert control.approval(ID, "design")["merged"] is False  # a machine user never approves
    repo.merge("main", path_of(ID, "design"), "# D", by="grace")
    found = control.approval(ID, "design")
    assert found["merged"] is True and found["merged_by"] == "grace" and found["branch"] == "main"
    with pytest.raises(ControlError) as exc:  # a change after the merge starts a new feature
        commit_approved(control, ID, "design", "# D2", {})
    assert exc.value.code == "already_done"


def test_artifacts_need_the_feature_branch():
    control = ControlRepository(FakeRepo(), by="ada")
    with pytest.raises(ControlError) as exc:
        commit_approved(control, ID, "design", "# D", {})
    assert exc.value.code == "not_found" and BRANCH in exc.value.message


def test_writes_go_to_the_branch_and_bring_it_back_after_a_deletion(repo):
    control = ControlRepository(repo, by="system")
    control.record(ID, {"action": "targets", "results": {"repositories": ["org/app"]}})
    doc = yaml.safe_load(repo.files[(BRANCH, links_path(ID))])
    assert doc["writes"][0]["by"] == "system" and targets(doc) == ["org/app"]
    repo.heads.discard(BRANCH)
    control.record(ID, {"action": "implementation_pull_request", "results": {}})
    assert BRANCH in repo.heads  # recreated from main; main is never written


def test_old_target_records_still_name_their_repositories():
    links = {"writes": [{"action": "open_branches", "results": {"branch": "feature/x", "org/a": "created"}}]}
    assert targets(links) == ["org/a"]


def _approved_feature(repo, control):
    commit_approved(control, ID, "feature", "# Refunds for cards\n", {"summary": "Refunds for cards"})
    commit_approved(control, ID, "design", "# D", {})
    control.record(ID, {"action": "jira", "results": {"feature": "PAY-1", "stories": ["PAY-2"]}})


def test_the_feature_pull_request_needs_every_artifact_and_opens_once(repo):
    control = ControlRepository(repo, by="ada")
    _approved_feature(repo, control)
    with pytest.raises(ControlError) as exc:
        open_feature(control, ID, ["org/app"], description="d", footer="f")
    assert "plan-app.md" in exc.value.message
    commit_approved(control, ID, plan_kind("org/app"), "# P", {"repo": "org/app"})
    out = open_feature(control, ID, ["org/app"], description="Why.", footer="Merging approves it.")
    pr = repo.created[0]
    assert pr["branch"] == BRANCH and pr["base"] == "main" and pr["title"] == "[agentic-sdlc] Refunds for cards"
    assert f"Control ID: {ID}" in pr["body"] and "Jira: PAY-1 PAY-2" in pr["body"]
    assert out["pull_request"]["pull_request"] == 10
    again = open_feature(control, ID, ["org/app"], description="Why.", footer="")
    assert again["already_open"] is True and len(repo.created) == 1


def test_an_implementation_needs_the_merged_plan_and_goes_into_the_default_branch(repo):
    control = ControlRepository(repo, by="system", system_accounts=["sdlc-bot"])
    _approved_feature(repo, control)
    target = FakeRepo()
    entry = {"repo": "org/app", "default_branch": "develop"}
    with pytest.raises(ControlError) as exc:
        open_implementation(control, target, entry, ID, description="d", footer="f")
    assert exc.value.code == "not_approved"
    repo.merge("main", path_of(ID, plan_kind("org/app")), "# P", by="grace")
    repo.merge("main", path_of(ID, "feature"), "# Refunds for cards", by="grace")
    assert require_merged(control, ID, plan_kind("org/app"))["merged_by"] == "grace"
    with pytest.raises(ControlError) as exc:
        open_implementation(control, target, entry, ID, description="d", footer="f")
    assert exc.value.code == "not_found"  # pushed first
    target.heads.add(BRANCH)
    out = open_implementation(control, target, entry, ID, description="Change.", footer="By the system.")
    pr = target.created[0]
    assert pr["branch"] == BRANCH and pr["base"] == "develop" and pr["title"].startswith("[agentic-sdlc] ")
    assert "Jira: PAY-1 PAY-2" in pr["body"] and out["jira_keys"] == ["PAY-1", "PAY-2"]
    again = open_implementation(control, target, entry, ID, description="", footer="")
    assert again["already_open"] is True


def test_open_pull_requests_carry_their_feature(repo):
    repo.prs = [
        OpenPullRequest(1, "[agentic-sdlc] Refunds", "https://x/1", BRANCH, "ada"),
        OpenPullRequest(2, "other", "https://x/2", "fix/typo"),
    ]
    found = ControlRepository(repo).open_pull_requests()
    assert found[0]["control_id"] == ID and "control_id" not in found[1]
