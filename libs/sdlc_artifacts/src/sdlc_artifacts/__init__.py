"""Team artifacts (FR-ART-002, DEC-0030): artifacts that belong to a team, not to a user, under
`artifacts/teams/<team>/<name>/` of the artifact bucket, mounted as a folder (Cloud Storage FUSE, or a plain folder
locally and in tests).

Only the system identity writes them (event_agent_mcp, `save`); user_agent_mcp reads them for the team's members
(`list`, `read`) and never changes or deletes one. Each version is two objects, `<NNNN>.json` (metadata) and
`<NNNN>.content`, as a user's artifacts are, so the bucket's lifecycle rule on `artifacts/teams/` deletes each version
30 days after it was written: the latest version, the last update, is kept longest.

Every path is built here from a checked team ID and artifact name; nothing a caller passes can leave the team's prefix.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

PREFIX = Path("artifacts") / "teams"
TEAM = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
LABEL_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
LABEL = re.compile(r"^[A-Za-z0-9._:/ -]{1,200}$")
RESERVED = {"name", "version", "team", "content_type", "size", "created_at", "versions", "content"}


class NotFound(LookupError):
    """No such team artifact (or version)."""


class Invalid(ValueError):
    """A team, name, content type or label that is not allowed."""


def check_team(team: object) -> str:
    if not isinstance(team, str) or not TEAM.match(team):
        raise Invalid("a team ID is lowercase letters, digits, '_' or '-'")
    return team


def check_name(name: object) -> str:
    if not isinstance(name, str) or not NAME.match(name) or ".." in name:
        raise Invalid("an artifact name is 1-100 letters, digits, '.', '_' or '-'")
    return name


class TeamArtifacts:
    """Team artifacts below `root` (the mount of the artifact bucket's root, `<root>/artifacts/teams/...`)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _team_dir(self, team: str) -> Path:
        return self.root / PREFIX / check_team(team)

    def _dir(self, team: str, name: str) -> Path:
        base = self._team_dir(team)
        path = base / check_name(name)
        if path.resolve().parent != base.resolve():  # defence in depth: never leave the team's prefix
            raise Invalid("name leaves the team's artifacts")
        return path

    @staticmethod
    def _versions(path: Path) -> list[int]:
        if not path.is_dir():
            return []
        return sorted(int(p.stem) for p in path.glob("*.json") if p.stem.isdigit())

    @staticmethod
    def _meta(path: Path, version: int) -> dict:
        return json.loads((path / f"{version:04d}.json").read_text(encoding="utf-8"))

    def list(self, team: str) -> list[dict]:
        """The team's artifacts, each its latest version's metadata with the list of versions kept."""
        base = self._team_dir(team)
        if not base.is_dir():
            return []
        found = []
        for path in sorted(p for p in base.iterdir() if p.is_dir()):
            versions = self._versions(path)
            if versions:
                found.append({**self._meta(path, versions[-1]), "versions": versions})
        return found

    def read(self, team: str, name: str, version: int | None = None) -> dict:
        path = self._dir(team, name)
        versions = self._versions(path)
        if not versions or (version is not None and version not in versions):
            raise NotFound(name)
        version = version or versions[-1]
        content = (path / f"{version:04d}.content").read_text(encoding="utf-8")
        return {**self._meta(path, version), "versions": versions, "content": content}

    def save(
        self,
        team: str,
        name: str,
        content: str,
        *,
        content_type: str = "text/markdown",
        max_bytes: int = 1_000_000,
        labels: dict[str, str] | None = None,
    ) -> dict:
        """A new version of the team's artifact (the system identity only). `labels` are short metadata shown in the
        list, such as kind, state, fingerprint and title."""
        data = content.encode("utf-8")
        if len(data) > max_bytes:
            raise Invalid(f"a team artifact holds at most {max_bytes} bytes")
        if not LABEL.match(content_type):
            raise Invalid("unexpected content type")
        labels = labels or {}
        for key, value in labels.items():
            if not LABEL_KEY.match(key) or key in RESERVED or not isinstance(value, str) or not LABEL.match(value):
                raise Invalid(f"label {key!r} is not allowed")
        path = self._dir(team, name)
        path.mkdir(parents=True, exist_ok=True)
        version = (self._versions(path) or [0])[-1] + 1
        while True:
            try:
                with open(path / f"{version:04d}.content", "xb") as handle:  # exclusive: no overwrite
                    handle.write(data)
                break
            except FileExistsError:
                version += 1
        meta = {
            **labels,
            "name": name,
            "version": version,
            "team": team,
            "content_type": content_type,
            "size": len(data),
            "created_at": datetime.now(UTC).isoformat(),
        }
        (path / f"{version:04d}.json").write_text(json.dumps(meta), encoding="utf-8")
        return meta
