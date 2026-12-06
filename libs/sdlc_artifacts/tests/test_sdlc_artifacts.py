import pytest
from sdlc_artifacts import Invalid, NotFound, TeamArtifacts


def test_versions_are_kept_and_the_latest_is_listed(tmp_path):
    store = TeamArtifacts(tmp_path)
    first = store.save("sdlc-platform", "incident-abc", "# one", labels={"kind": "incident", "state": "open"})
    assert first["version"] == 1 and first["team"] == "sdlc-platform" and first["kind"] == "incident"
    store.save("sdlc-platform", "incident-abc", "# two", labels={"kind": "incident", "state": "confirmed"})
    assert (tmp_path / "artifacts/teams/sdlc-platform/incident-abc/0002.content").read_text() == "# two"
    [listed] = store.list("sdlc-platform")
    assert listed["version"] == 2 and listed["state"] == "confirmed" and listed["versions"] == [1, 2]
    assert store.read("sdlc-platform", "incident-abc")["content"] == "# two"
    assert store.read("sdlc-platform", "incident-abc", 1)["content"] == "# one"


def test_one_team_never_reaches_another(tmp_path):
    store = TeamArtifacts(tmp_path)
    store.save("payments", "bug-1", "x")
    assert store.list("ledger") == []
    with pytest.raises(NotFound):
        store.read("ledger", "bug-1")
    with pytest.raises(NotFound):
        store.read("payments", "bug-1", 9)


@pytest.mark.parametrize(
    ("team", "name", "labels"),
    [
        ("../users", "x", {}),
        ("Payments", "x", {}),
        ("payments", "../x", {}),
        ("payments", "a..b", {}),
        ("payments", "x", {"version": "7"}),
        ("payments", "x", {"Bad": "y"}),
        ("payments", "x", {"title": "line\nbreak"}),
    ],
)
def test_names_and_labels_are_checked(tmp_path, team, name, labels):
    with pytest.raises(Invalid):
        TeamArtifacts(tmp_path).save(team, name, "x", labels=labels)


def test_size_is_limited(tmp_path):
    with pytest.raises(Invalid):
        TeamArtifacts(tmp_path).save("payments", "x", "abc", max_bytes=2)
