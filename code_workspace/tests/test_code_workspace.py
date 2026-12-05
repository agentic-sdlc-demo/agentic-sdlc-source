"""The Code Workspace against a local bare repository: checkout, change, build and test, push to the feature's
agentic-sdlc/feature/ branch only, and no token for the repository's own commands (DEC-0015, DEC-0018)."""

import json
import os
import subprocess
import sys

import pytest
from code_workspace.__main__ import main
from code_workspace.run import execute, execute_request

TOKEN = "ghp_system-token-not-for-builds"
ENV = {**os.environ, "SYSTEM_TOKEN_GITHUB": TOKEN}
PY = f'"{sys.executable}"'


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def remote(tmp_path):
    try:
        subprocess.run(["git", "--version"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git is not available")
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    git(tmp_path, "init", "-q", "--bare", str(bare))
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    (seed / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    git(seed, "add", ".")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q", "-m", "seed")
    git(seed, "push", "-q", str(bare), "main", "main:feature/F-20261126-x")
    return bare


def request(remote, **overrides):
    return {
        "repo": "org/app",
        "provider": "github",
        "clone_url": remote.as_uri(),
        "base": "feature/F-20261126-x",
        "start": "main",
        "branch": "agentic-sdlc/feature/F-20261126-x",
        "changes": [{"path": "pkg/refunds.py", "content": "def refund():\n    return 2\n"}],
        "message": "F-20261126-x: refunds",
        "commands": {"test": [f'{PY} -c "import pkg.refunds as r; assert r.refund() == 2"']},
        **overrides,
    }


def test_a_change_is_built_tested_and_pushed_to_its_sdlc_branch(remote):
    result = execute(request(remote), ENV)
    assert result["ok"] and result["pushed"] and result["steps"][0]["exit_code"] == 0, result
    assert git(remote, "rev-parse", "agentic-sdlc/feature/F-20261126-x") == result["commit"]
    assert git(remote, "rev-parse", "feature/F-20261126-x") != result["commit"]  # the feature branch is untouched
    # the next execution continues from the pushed branch
    again = execute(request(remote, changes=[{"path": "app.py", "delete": True}], commands={}), ENV)
    assert again["pushed"] and git(remote, "show", "agentic-sdlc/feature/F-20261126-x:pkg/refunds.py").startswith(
        "def refund"
    )
    files = git(remote, "ls-tree", "-r", "--name-only", "agentic-sdlc/feature/F-20261126-x").split()
    assert files == ["pkg/refunds.py"]


def test_a_failing_test_is_a_result_not_an_error(remote):
    failing = {"test": [f"{PY} -c \"import sys; print('boom'); sys.exit(3)\"", f'{PY} -c "print(1)"']}
    result = execute(request(remote, commands=failing), ENV)
    assert not result["ok"] and result["pushed"]  # pushed so the agent can fix it on the same branch
    assert [s["exit_code"] for s in result["steps"]] == [3] and "boom" in result["steps"][0]["log_tail"]


# A lock step that regenerates lock.txt from manifest.txt, and also leaves a stray file and edits the change set.
LOCK_SCRIPT = (
    "import pathlib as p; m = p.Path('manifest.txt').read_text(); p.Path('lock.txt').write_text('locked:' + m); "
    "p.Path('stray.log').write_text('x'); p.Path('manifest.txt').write_text('tampered')"
)
LOCK = {"when": ["manifest.txt", "*/manifest.txt"], "run": [f'{PY} -c "{LOCK_SCRIPT}"'], "files": ["lock.txt"]}


def test_the_lock_step_commits_the_lockfile_with_its_manifest_and_nothing_else(remote):
    changes = [{"path": "manifest.txt", "content": "dep==2\n"}]
    check = f"{PY} -c \"import pathlib as p; assert p.Path('lock.txt').read_text() == 'locked:dep==2\\n'\""
    result = execute(request(remote, changes=changes, lock=LOCK, commands={"test": [check]}), ENV)
    assert result["ok"] and result["pushed"], result
    assert [s["name"] for s in result["steps"]] == ["lock", "test"] and result["lock_files"] == ["lock.txt"]
    branch = "agentic-sdlc/feature/F-20261126-x"
    assert git(remote, "show", f"{branch}:lock.txt") == "locked:dep==2"
    assert git(remote, "show", f"{branch}:manifest.txt") == "dep==2"  # the change set's version, not the step's
    assert "stray.log" not in git(remote, "ls-tree", "-r", "--name-only", branch).split()
    assert git(remote, "rev-list", "--count", branch) == "2"  # one commit: the change set and its lockfile


def test_the_lock_step_runs_only_when_a_manifest_changes(remote):
    result = execute(request(remote, lock=LOCK), ENV)
    assert result["ok"] and [s["name"] for s in result["steps"]] == ["test"] and result["lock_files"] == []


def test_a_change_set_never_writes_a_lockfile_and_a_failed_lock_step_pushes_nothing(remote):
    own = [{"path": "manifest.txt", "content": "a"}, {"path": "lock.txt", "content": "hand-written"}]
    refused = execute(request(remote, changes=own, lock=LOCK), ENV)
    assert not refused["pushed"] and "lock.txt" in refused["error"]
    failing = {**LOCK, "run": [f"{PY} -c \"import sys; print('no registry'); sys.exit(1)\""]}
    failed = execute(request(remote, changes=[{"path": "manifest.txt", "content": "a"}], lock=failing), ENV)
    assert not failed["ok"] and not failed["pushed"] and failed["steps"][0]["name"] == "lock"
    assert "no registry" in failed["steps"][0]["log_tail"]
    assert "agentic-sdlc/feature/F-20261126-x" not in git(remote, "branch", "--list")


def test_the_repositorys_commands_never_see_the_token(remote):
    check = "import os, sys; sys.exit(any(k.startswith(('SYSTEM_TOKEN', 'GIT_CONFIG')) for k in os.environ))"
    leak = f'{PY} -c "{check}"'
    result = execute(request(remote, commands={"test": [leak]}), ENV)
    assert result["ok"], result["steps"]
    assert TOKEN not in json.dumps(result)


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"branch": "feature/F-20261126-x"}, "only an agentic-sdlc/feature/ branch"),
        ({"branch": "main"}, "only an agentic-sdlc/feature/ branch"),
        ({"changes": [{"path": "../outside.py", "content": "x"}]}, "not a path inside"),
        ({"changes": [{"path": ".git/hooks/pre-commit", "content": "x"}]}, "not a path inside"),
        ({"provider": "gitlab"}, "no system connection"),
    ],
)
def test_refusals(remote, overrides, error):
    result = execute(request(remote, **overrides), ENV)
    assert not result["ok"] and not result["pushed"] and error in result["error"]


def test_no_token_no_run(remote):
    result = execute(request(remote), {k: v for k, v in ENV.items() if k != "SYSTEM_TOKEN_GITHUB"})
    assert result["error"] == "no system connection for this provider"


def test_the_job_reads_its_request_from_the_mount(remote, tmp_path, monkeypatch):
    folder = tmp_path / "mount" / "artifacts" / "system" / "runs" / "d-1_ci_implement" / "workspace-1"
    folder.mkdir(parents=True)
    (folder / "request.json").write_text(json.dumps(request(remote, commands={})), encoding="utf-8")
    monkeypatch.setenv("SYSTEM_TOKEN_GITHUB", TOKEN)
    monkeypatch.setenv("STORE_MOUNT_PATH", str(tmp_path / "mount"))
    monkeypatch.setenv("REQUEST_PATH", "artifacts/system/runs/d-1_ci_implement/workspace-1")
    assert main() == 0
    assert json.loads((folder / "result.json").read_text(encoding="utf-8"))["pushed"] is True
    monkeypatch.setenv("REQUEST_PATH", "../../etc")
    assert main() == 2
    assert execute_request(folder / "request.json", ENV)["pushed"] is False  # nothing new to push
