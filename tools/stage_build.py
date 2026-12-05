"""Stage a component as a self-contained folder laid out exactly as it runs, with a Dockerfile that only copies it.

    uv run python tools/stage_build.py <component folder>... [--out DIR] [--allow-dirty]
    uv run python tools/stage_build.py --all [--out DIR] [--allow-dirty]
    uv run python tools/stage_build.py [<component folder>... | --all] --config-env ENV... [--config-by NAME]
    docker build -t <name> <staged folder>

The source always runs from /app, where the components' own Dockerfiles put their files, so no path changes:

- agents (interactive_agents/, event_based_agents/): the staged folder is the image's /, with pyproject.toml beside
  `app/`, which holds the source and `agent_app.py`, calling the component's main();
- every other component: the staged folder is /app itself, with `main.py` beside the source, calling main().

Python puts a script's own folder on sys.path, so either launcher imports the source beside it.

The source is the component's package and every workspace library under libs/ it depends on (transitively, from
uv.lock), as plain files (nothing is built into a wheel), with the files its Dockerfile copies (such as skills/ or
knowledge/) at the destination that Dockerfile gives them. `pyproject.toml` lists the third-party dependencies,
pinned from uv.lock. The Dockerfile copies the folder, installs those dependencies from the package index given by
the build argument PYTHON_INDEX_URL (default PyPI; a private index that mirrors it in a regulated environment, with
uv itself installed from it too), sets the component's variables and starts the launcher. Base image, system
packages, user, port and health check come from the component's own Dockerfile.

`--all` stages every Python component with a Dockerfile, and sdlc_ui. sdlc_ui already builds from its own folder,
so it is copied as it is: every file git sees there, unchanged, with its own Dockerfile (whose build argument
NPM_CONFIG_REGISTRY names the npm registry). All components go into one folder, agentic-sdlc-<commit>/, under
.build/ or `--out`, one subfolder per component. Files the repository's .dockerignore excludes are left out. For
reference, each subfolder gets the component's README.md and agentic-sdlc-<commit>/ the repository's README.md;
neither goes into an image.

`--config-env ENV` (repeatable) also stages each target environment's configuration in its own folder,
agentic-sdlc-<commit>/config/ENV/: the shared YAML and config/env/ENV/ are validated and compiled exactly as
`sdlc-config publish` does (packaging stops on any problem, before anything is staged), and the result is laid out
as the configuration bucket holds it, already activated:

- store/bundles/<version>.json: the compiled bundle, recording the package's commit;
- store/active.json: names that bundle, activated by --config-by (default: git user.name), with no previous version;
- store/activations/<time>-<version>.json: the activation record;
- source/: the YAML it was compiled from (the shared files and env/ENV/), for review only.

Copying config/ENV/store/ to the root of that environment's configuration bucket makes it the active configuration;
services pick it up within CONFIG_REFRESH_SECONDS. config/env/ENV/ is git-ignored, so the commit does not name it: the
bundle's version, a hash of its content, does.

An agent with a deploy.py (it runs on Agent Runtime) also gets `agent_runtime/` in its package, which its image leaves
out: `source.tar.gz`, the source archive its deploy.py would send (the same files, made byte for byte the same from
the same commit), and `engine.json`, the rest of the engine's specification (entry point, Python version, class
methods, commit). The Terraform bundle deploys the engine from these two files.

Every package also carries terraform/, a copy of infra/standalone/: the Terraform of a whole environment (shared
resources, and one file per component, which its pipeline applies once the component's image or package is set).
Staging the same commit again replaces the bundle's files there and keeps the local ones: variables files, state,
plans, backend.tf and .terraform/.
"""

import argparse
import fnmatch
import gzip
import hashlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT_FOLDERS = ("interactive_agents/", "event_based_agents/")
AS_IS = ("sdlc_ui",)  # components that already build from their own folder: copied unchanged
BUILD_DIR = "/app"  # where the components' own Dockerfiles put the build stage's files
CODE_DIR = "/app"  # where the staged source runs, so the paths in those Dockerfiles stay as they are
DEFAULT_INDEX = "https://pypi.org/simple"
UV_IMAGE = re.compile(r"COPY --from=(\S*astral-sh/uv\S*) /uv /bin/uv")


def run(*args: str) -> str:
    return subprocess.run(list(args), cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def require_clean(allow_dirty: bool) -> str:
    if run("git", "status", "--porcelain") and not allow_dirty:
        sys.exit("uncommitted changes: commit first (the folder is named after its commit)")
    return run("git", "rev-parse", "--short=12", "HEAD")


def pyproject(folder: Path) -> dict:
    return tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))


def all_components() -> list[Path]:
    """Every workspace member with a Dockerfile."""
    members = pyproject(ROOT)["tool"]["uv"]["workspace"]["members"]
    return [ROOT / m for m in members if (ROOT / m / "Dockerfile").is_file()]


def workspace_packages(uv_package: str) -> list[str]:
    """Folders of the package and of every workspace package it depends on, transitively, from uv.lock."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = {p["name"]: p for p in lock["package"]}
    found: list[str] = []
    seen: set[str] = set()
    pending = [uv_package]
    while pending:
        name = pending.pop()
        if name in seen or name not in packages:
            continue
        seen.add(name)
        path = packages[name].get("source", {}).get("editable")
        if path is None:
            continue  # third-party: in pyproject.toml's dependencies
        found.append(path)
        pending.extend(d["name"] for d in packages[name].get("dependencies", []))
    return sorted(found)


def source_packages(folder: Path) -> list[Path]:
    """The import packages a workspace project ships (its wheel's `packages`, by default src/<name>)."""
    project = pyproject(folder)
    wheel = project.get("tool", {}).get("hatch", {}).get("build", {}).get("targets", {}).get("wheel", {})
    return [folder / p for p in wheel.get("packages", ["src/" + project["project"]["name"].replace("-", "_")])]


def dockerignore() -> list[str]:
    path = ROOT / ".dockerignore"
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    return [line.strip().rstrip("/") for line in lines if line.strip() and not line.startswith("#")]


def ignored(rel: str, patterns: list[str]) -> bool:
    """A path, or any folder above it, matches a .dockerignore pattern."""
    parts = rel.split("/")
    prefixes = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    return any(
        fnmatch.fnmatch(p, pat) or fnmatch.fnmatch(p, pat.removeprefix("**/")) for p in prefixes for pat in patterns
    )


def copy_into(source: Path, target: Path, patterns: list[str]) -> None:
    """A repository file or folder to a path in the staged folder, leaving out what .dockerignore excludes."""
    if not source.exists():
        sys.exit(f"the Dockerfile copies {source.relative_to(ROOT).as_posix()}, which does not exist")
    files = [source] if source.is_file() else sorted(p for p in source.rglob("*") if p.is_file())
    for path in files:
        if ignored(path.relative_to(ROOT).as_posix(), patterns):
            continue
        destination = target if source.is_file() else target / path.relative_to(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)


def instructions(text: str) -> list[str]:
    """The Dockerfile's instructions, continuation lines joined, comments dropped."""
    result: list[str] = []
    current = ""
    for line in text.splitlines():
        if not current and (not line.strip() or line.lstrip().startswith("#")):
            continue
        current += line
        if line.endswith("\\"):
            current += "\n"
            continue
        result.append(current)
        current = ""
    return result


class Runtime:
    """What the staged Dockerfile keeps from the component's own runtime stage."""

    def __init__(self, dockerfile: str) -> None:
        all_lines = instructions(dockerfile)
        starts = [i for i, line in enumerate(all_lines) if line.upper().startswith("FROM ")]
        if len(starts) < 2:
            sys.exit("the Dockerfile needs a build stage and a runtime stage")
        # The uv version of the component's own build, installed from the package index rather than its image.
        uv_image = next((m.group(1) for line in all_lines if (m := UV_IMAGE.match(line))), None)
        if not uv_image or ":" not in uv_image:
            sys.exit("the Dockerfile's build stage copies no versioned uv image (ghcr.io/astral-sh/uv:<version>)")
        self.uv_version = uv_image.rpartition(":")[2]
        stage = all_lines[starts[-1] :]
        self.base = stage[0].split()[1]
        self.system: list[str] = []  # RUN: system packages
        self.copies: list[tuple[str, str]] = []  # (repository path, destination)
        self.env: dict[str, str] = {}
        self.tail: list[str] = []  # USER, EXPOSE, HEALTHCHECK
        self.cmd: list[str] = []
        for line in stage[1:]:
            word, _, rest = line.partition(" ")
            word = word.upper()
            if word == "RUN":
                self.system.append(line)
            elif word == "COPY":
                self._copy(rest.split())
            elif word == "ENV":
                for pair in rest.split():
                    key, _, value = pair.partition("=")
                    self.env[key] = value
            elif word in ("USER", "EXPOSE", "HEALTHCHECK"):
                self.tail.append(line)
            elif word in ("CMD", "ENTRYPOINT"):
                self.cmd = json.loads(rest)

    def _copy(self, words: list[str]) -> None:
        flags = [w for w in words if w.startswith("--")]
        *sources, destination = [w for w in words if not w.startswith("--")]
        build = any(f == "--from=build" for f in flags)
        for source in sources:
            if build and source.rstrip("/") == f"{BUILD_DIR}/.venv":
                continue  # replaced by installing from pyproject.toml
            # The build stage copied the repository to /app, so /app/<path> is the repository's <path>.
            repo = source.removeprefix(f"{BUILD_DIR}/") if build else source
            self.copies.append((repo.rstrip("/"), destination.rstrip("/")))


LAUNCHER = '''"""Starts {name}: its source and libraries are next to this file, in /app."""

from {module} import {function}

if __name__ == "__main__":
    raise SystemExit({function}())
'''


def entry_point(cmd: list[str], scripts: dict[str, str]) -> tuple[str, str, list[str]]:
    """The module and function a Dockerfile's CMD runs, and its arguments: a console script (`module:function`) or
    `python -m <package>` (its __main__.main). ("", "", []) for anything else."""
    if cmd and cmd[0] in scripts:
        module, _, function = scripts[cmd[0]].partition(":")
        return module, function, cmd[1:]
    if len(cmd) >= 3 and cmd[0] in ("python", "python3") and cmd[1] == "-m":
        return f"{cmd[2]}.__main__", "main", cmd[3:]
    return "", "", []


def stage(component: Path, commit: str, folder: Path) -> Path:
    """Agents: the folder is the image's /, with pyproject.toml beside app/, which holds the source and agent_app.py.
    Other components: the folder is /app itself, with main.py beside the source. Either way the source and its
    launcher are in /app, where the component's own Dockerfile put its files, so no path in it changes."""
    source = component.relative_to(ROOT).as_posix()
    agent = source.startswith(AGENT_FOLDERS)
    root, code = ("/", folder / "app") if agent else (CODE_DIR, folder)
    launcher = "agent_app.py" if agent else "main.py"
    runtime = Runtime((component / "Dockerfile").read_text(encoding="utf-8"))
    project = pyproject(component)["project"]
    module, function, arguments = entry_point(runtime.cmd, project.get("scripts", {}))
    if not module:
        sys.exit(f"{source}/Dockerfile's CMD is neither a console script nor `python -m`: {runtime.cmd}")
    patterns = dockerignore()
    if folder.exists():
        shutil.rmtree(folder)
    code.mkdir(parents=True)

    for path in workspace_packages(project["name"]):
        for package in source_packages(ROOT / path):
            shutil.copytree(package, code / package.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for repo, destination in runtime.copies:
        if not destination.startswith(CODE_DIR + "/"):
            sys.exit(f"{source}/Dockerfile copies {repo} to {destination}, outside {CODE_DIR}")
        copy_into(ROOT / repo, code / destination.removeprefix(CODE_DIR + "/"), patterns)

    requirements = run(
        shutil.which("uv") or "uv",
        *("export", "--package", project["name"], "--no-dev", "--no-hashes", "--no-emit-workspace", "--frozen"),
        *("--no-header", "--no-annotate"),
    ).splitlines()
    dependencies = "".join(f"    {json.dumps(r.strip())},\n" for r in requirements if r.strip())
    (folder / "pyproject.toml").write_text(
        f"# Staged by tools/stage_build.py from {source} (commit {commit}): the third-party dependencies, pinned\n"
        f"# from uv.lock. The source runs as it is, started by {launcher}; this project is never built.\n"
        "[project]\n"
        f'name = "{project["name"]}"\n'
        f'version = "{project["version"]}"\n'
        f'requires-python = "{project.get("requires-python", ">=3.12")}"\n'
        f"dependencies = [\n{dependencies}]\n",
        encoding="utf-8",
    )

    text = LAUNCHER.format(name=component.name, module=module, function=function)
    (code / launcher).write_text(text, encoding="utf-8")
    base = root.rstrip("/")
    command = ["python", f"{CODE_DIR}/{launcher}", *arguments]
    env = {k: v for k, v in runtime.env.items() if not (k == "PATH" and ".venv" in v)}

    lines = [
        f"# Self-contained build of {component.name}, staged by tools/stage_build.py from {source}/Dockerfile",
        f"# (commit {commit}). Build context: this folder, which is {root} in the image (source in {CODE_DIR}):",
        f"#   docker build -t {project['name']} .",
        f"FROM {runtime.base}",
        *runtime.system,
        f"WORKDIR {CODE_DIR}",
        f"COPY . {root}",
        "# The Python package index: PyPI, or the environment's private index that mirrors it.",
        f"ARG PYTHON_INDEX_URL={DEFAULT_INDEX}",
        "RUN PIP_INDEX_URL=$PYTHON_INDEX_URL pip install --no-cache-dir --root-user-action=ignore "
        f"uv=={runtime.uv_version} \\",
        f"    && UV_DEFAULT_INDEX=$PYTHON_INDEX_URL uv pip install --system --no-cache --compile-bytecode "
        f"-r {base}/pyproject.toml \\",
        "    && pip uninstall --yes --root-user-action=ignore uv",
        *([f"ENV {' '.join(f'{k}={v}' for k, v in env.items())}"] if env else []),
        *runtime.tail,
        f"ENTRYPOINT {json.dumps(command)}",
    ]
    (folder / "Dockerfile").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if (component / "README.md").is_file():  # reference only: kept out of the image
        shutil.copy2(component / "README.md", folder / "README.md")
    ignore = ["Dockerfile", ".dockerignore", "README.md", "**/__pycache__"]
    if agent and (component / "deploy.py").is_file():
        stage_agent_runtime(component, commit, folder / "agent_runtime")
        ignore.append("agent_runtime")
    (folder / ".dockerignore").write_text("\n".join(ignore) + "\n", encoding="utf-8")
    return folder


AGENT_RUNTIME_README = """# Agent Runtime engine of {package}

Staged by tools/stage_build.py (commit {commit}); the Terraform bundle's `{package}.tf` deploys it.

- `source.tar.gz`: the source Agent Runtime runs, as `{deploy}` sends it ({entries} entries, sha256
  {sha256}): `{package}/` with its skills in `{package}/skills/`, the libraries it imports at runtime, and
  `requirements.txt` (third-party dependencies, pinned from uv.lock, installed by Agent Runtime). The source files
  are those in `../app/`, from the same commit, laid out as Agent Runtime loads them.
- `engine.json`: entry point, Python version, class methods and commit of the engine. Its environment variables,
  service account and scaling are set by the Terraform bundle.
"""


def deterministic_archive(folder: Path) -> bytes:
    """folder's files as a tar.gz with fixed times, owners and modes in name order: the same files, the same bytes,
    so Terraform sees a change only when the source changes."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for path in sorted(folder.rglob("*"), key=lambda p: p.relative_to(folder).as_posix()):
            info = tar.gettarinfo(str(path), arcname=path.relative_to(folder).as_posix())
            info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
            info.mode = 0o755 if path.is_dir() else 0o644
            if path.is_file():
                with path.open("rb") as handle:
                    tar.addfile(info, handle)
            else:
                tar.addfile(info)
    packed = io.BytesIO()
    with gzip.GzipFile(fileobj=packed, mode="wb", mtime=0) as gz:
        gz.write(raw.getvalue())
    return packed.getvalue()


def stage_agent_runtime(component: Path, commit: str, folder: Path) -> None:
    """The engine's source archive and specification, made as the agent's deploy.py makes them (its TARGET, staged by
    tools/agent_runtime_deploy.py), for the Terraform bundle."""
    import agent_runtime_deploy

    spec = importlib.util.spec_from_file_location(f"{component.name}_deploy", component / "deploy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    target = module.TARGET
    source = agent_runtime_deploy.stage(target, commit)
    entries = [target.package, *target.runtime_libs, "requirements.txt"]
    tree = folder / "_tree"
    if folder.exists():
        shutil.rmtree(folder)
    for entry in entries:  # only what deploy.py archives
        (shutil.copytree if (source / entry).is_dir() else shutil.copy2)(source / entry, tree / entry)
    archive = deterministic_archive(tree)
    shutil.rmtree(tree)
    (folder / "source.tar.gz").write_bytes(archive)
    engine = {
        "package": target.package,
        "description": target.description,
        "commit": commit,
        "entrypoint_module": f"{target.package}.app",
        "entrypoint_object": "app",
        "requirements_file": "requirements.txt",
        "python_version": "3.12",
        "agent_framework": "custom",
        "source_sha256": hashlib.sha256(archive).hexdigest(),
        "class_methods": agent_runtime_deploy.class_methods(target, source),
    }
    (folder / "engine.json").write_text(json.dumps(engine, indent=2) + "\n", encoding="utf-8")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        count = len(tar.getnames())
    text = AGENT_RUNTIME_README.format(
        package=target.package,
        deploy=(component / "deploy.py").relative_to(ROOT).as_posix(),
        commit=commit,
        entries=count,
        sha256=engine["source_sha256"],
    )
    (folder / "README.md").write_text(text, encoding="utf-8")


TERRAFORM = "infra/standalone"
# What a person or pipeline adds to terraform/ when deploying from it: kept when the package is staged again.
TERRAFORM_LOCAL = (
    "*.tfvars",
    "*.tfvars.json",
    "*.tfstate",
    "*.tfstate.*",
    ".terraform.tfstate.lock.info",
    "*.tfplan",
    "backend.tf",
    ".terraform",
)


def copy_terraform(folder: Path) -> None:
    """infra/standalone/ as git sees it (no .terraform/, state or variables files), to terraform/. Staging again
    replaces the bundle's files and keeps the local ones (TERRAFORM_LOCAL: variables, state, plans, backend.tf,
    .terraform/) at the top of terraform/."""
    if folder.exists():
        for path in folder.iterdir():
            if any(fnmatch.fnmatch(path.name, pattern) for pattern in TERRAFORM_LOCAL):
                continue
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
    for rel in run("git", "ls-files", "--cached", "--others", "--exclude-standard", "--", TERRAFORM).splitlines():
        path = ROOT / rel
        if path.is_file():
            target = folder / Path(rel).relative_to(TERRAFORM)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def copy_as_is(component: Path, folder: Path) -> Path:
    """A component that already builds from its own folder, copied unchanged: every file git sees there (tracked, or
    new and not ignored), so local output such as node_modules/ and .next/ stays out."""
    if folder.exists():
        shutil.rmtree(folder)
    source = component.relative_to(ROOT).as_posix()
    for rel in run("git", "ls-files", "--cached", "--others", "--exclude-standard", "--", source).splitlines():
        path = ROOT / rel
        if path.is_file():  # a tracked file deleted in the working tree is left out
            target = folder / Path(rel).relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    return folder


CONFIG_README = """# Configuration for environment {env}

Staged by tools/stage_build.py (commit {commit}). Bundle version {version}, activated by {by} at {at}.

- `store/`: what the configuration bucket holds. Copy it to the bucket's root, for example
  `gcloud storage cp --recursive store/* gs://<configuration bucket>/`. `active.json` already names the bundle, so
  services use it within CONFIG_REFRESH_SECONDS; it replaces whatever version was active.
- `source/`: the YAML the bundle was compiled from (the shared files and `env/{env}/`), for review only.
"""


def compile_envs(envs: list[str]) -> dict[str, dict]:
    """Every environment's compiled configuration, from the shared YAML and config/env/<env>/; stops, before anything
    is staged, if one is missing or does not validate."""
    from sdlc_config import CONFIG_DIR, compile_config

    configs: dict[str, dict] = {}
    for env in envs:
        if not (CONFIG_DIR / "env" / env).is_dir():
            sys.exit(f"config/env/{env}/ does not exist: nothing staged")
        compiled = compile_config(CONFIG_DIR, env)
        for warning in compiled.warnings:
            print(f"config/{env} warning: {warning}", file=sys.stderr)
        for problem in compiled.problems:
            print(f"config/{env} error: {problem}", file=sys.stderr)
        if not compiled.ok:
            sys.exit(f"configuration for env {env} does not validate: nothing staged")
        configs[env] = compiled.config
    return configs


def stage_config(env: str, config: dict, commit: str, folder: Path, by: str) -> str:
    """One environment's compiled configuration as a bundle, activated, in the bucket's layout under store/, with the
    source YAML under source/. Returns the bundle's version."""
    from datetime import UTC, datetime

    from sdlc_config import CONFIG_DIR
    from sdlc_config_store import make_bundle, make_pointer
    from sdlc_config_store.sources import bundle_name

    if folder.exists():
        shutil.rmtree(folder)
    store = folder / "store"
    store.mkdir(parents=True)

    now = datetime.now(UTC)
    bundle = make_bundle(env, config, git_sha=commit, now=now)
    version = bundle["version"]
    (store / bundle_name(version)).parent.mkdir(parents=True)
    (store / bundle_name(version)).write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    pointer = json.dumps(make_pointer(version, by, None, now), indent=2)
    (store / "activations").mkdir()
    (store / "activations" / f"{now.strftime('%Y%m%dT%H%M%S%fZ')}-{version}.json").write_text(pointer, encoding="utf-8")
    (store / "active.json").write_text(pointer, encoding="utf-8")

    source = folder / "source"
    source.mkdir()
    for path in sorted(CONFIG_DIR.glob("*.yaml")):
        shutil.copy2(path, source / path.name)
    shutil.copytree(CONFIG_DIR / "env" / env, source / "env" / env)
    text = CONFIG_README.format(env=env, commit=commit, version=version, by=by, at=now.isoformat())
    (folder / "README.md").write_text(text, encoding="utf-8")
    return version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("components", nargs="*", type=Path, help="component folders, such as a2a_router")
    parser.add_argument("--all", action="store_true", help="every Python component with a Dockerfile")
    parser.add_argument("--out", type=Path, help="where agentic-sdlc-<commit>/ is written; default: .build")
    parser.add_argument("--allow-dirty", action="store_true", help="stage uncommitted code (tests only)")
    parser.add_argument(
        "--config-env",
        action="append",
        default=[],
        help="also stage this environment's configuration, activated, in config/<env>/ (repeatable)",
    )
    parser.add_argument("--config-by", help="who the staged activation names (default: git user.name)")
    args = parser.parse_args(argv)

    known = all_components() + [ROOT / c for c in AS_IS]
    if args.all:
        components = known
    else:
        components = [c if c.is_absolute() else (ROOT / c).resolve() for c in args.components]
        if (not components and not args.config_env) or any(c not in known for c in components):
            names = ", ".join(c.relative_to(ROOT).as_posix() for c in known)
            sys.exit(f"give component folders, --all or --config-env; components with a Dockerfile: {names}")
    commit = require_clean(args.allow_dirty)
    parent = (args.out.resolve() if args.out else ROOT / ".build") / f"agentic-sdlc-{commit}"
    configs = compile_envs(list(dict.fromkeys(args.config_env)))  # first: a failure stops before anything is staged
    by = (args.config_by or run("git", "config", "user.name") or "unknown") if configs else ""
    for env, config in configs.items():
        version = stage_config(env, config, commit, parent / "config" / env, by)
        print(f"config/{env}: staged bundle {version}, active, in {parent / 'config' / env}")
    for component in components:
        folder = parent / component.name
        if component.relative_to(ROOT).as_posix() in AS_IS:
            copy_as_is(component, folder)
        else:
            stage(component, commit, folder)
        print(f"{component.relative_to(ROOT).as_posix()}: staged {folder}")
    copy_terraform(parent / "terraform")
    print(f"{TERRAFORM}: copied to {parent / 'terraform'}")
    shutil.copy2(ROOT / "README.md", parent / "README.md")  # the repository's README, for reference
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
