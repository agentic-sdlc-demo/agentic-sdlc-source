"""A team's context: its folder next to its YAML file (DEC-0020, DEC-0023).

`env/<env>/teams/<team>/` may hold:

- `instructions.md`: an addendum to the system instructions of every agent working for the team;
- `skills/<global skill>.md`: an extension of that global skill, appended after it;
- `skills/<team>-<words>/SKILL.md` (and reference files beside it): a skill of the team's own, listed and loaded
  only in the team's context;
- `templates/<feature|design|plan>.md`: the structure of that document, used instead of the skill's.

Everything is UTF-8 text within size limits; the compiled team carries it under `context`, so the bundle's hash
covers it and a change is a new version that a person activates."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

MAX_FILE = 32 * 1024
MAX_TEAM = 128 * 1024  # instructions, extensions and templates of one team
MAX_TEAM_SKILLS = 256 * 1024  # all of one team's skills
TEMPLATES = {
    # the headings (or, for the design, the header row) the drafting skills' rules need
    "feature": ("User stories", "Jira", "Sources"),
    "design": ("Story coverage", "Sources", "| Knowledge tags |"),
    "plan": ("Changes", "Tests", "Open questions"),
}
NOT_EXTENDABLE = {"knowledge-lookup"}  # DEC-0022
SCRIPT_SUFFIXES = {".py", ".sh", ".js", ".ts", ".ps1", ".bat", ".cmd", ".rb", ".pl", ".exe"}
FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


@dataclass
class Loaded:
    contexts: dict[str, dict[str, Any]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def global_skills(skills_dir: Path | None) -> set[str] | None:
    """The names of the global skills (folders with a SKILL.md); None when the folder is not there."""
    if skills_dir is None or not skills_dir.is_dir():
        return None
    return {p.parent.name for p in skills_dir.glob("*/SKILL.md")}


def _text(path: Path, where: str, problems: list[str]) -> str | None:
    data = path.read_bytes()
    if len(data) > MAX_FILE:
        problems.append(f"{where}: larger than {MAX_FILE // 1024} KiB")
        return None
    try:
        return data.decode("utf-8").replace("\r\n", "\n")  # the same text on every OS, so the same bundle
    except UnicodeDecodeError:
        problems.append(f"{where}: not UTF-8 text")
        return None


def _has(text: str, needed: str) -> bool:
    if needed.startswith("|"):
        label = needed.strip("| ").lower()
        return any(
            line.strip().startswith("|") and line.strip("| ").lower().startswith(label) for line in text.splitlines()
        )
    return any(
        line.lstrip().startswith("#") and line.lstrip("# ").strip().lower() == needed.lower()
        for line in text.splitlines()
    )


def _skill(team: str, folder: Path, where: str, team_tools: set[str], problems: list[str]) -> dict[str, Any] | None:
    name = folder.name
    if not re.fullmatch(rf"{re.escape(team)}-[a-z0-9]+(-[a-z0-9]+)*", name):
        problems.append(f"{where}: a team skill is named {team}-<words> (lowercase, joined by -)")
        return None
    files: dict[str, str] = {}
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        rel = path.relative_to(folder).as_posix()
        if path.suffix.lower() in SCRIPT_SUFFIXES or rel.startswith("scripts/"):
            problems.append(f"{where}/{rel}: team skills hold instructions and reference files, no scripts")
            continue
        text = _text(path, f"{where}/{rel}", problems)
        if text is not None:
            files[rel] = text
    body = files.get("SKILL.md")
    if body is None:
        problems.append(f"{where}: no SKILL.md")
        return None
    match = FRONT_MATTER.match(body)
    try:
        meta = yaml.safe_load(match.group(1)) if match else None
    except yaml.YAMLError:
        meta = None
    if not isinstance(meta, dict) or meta.get("name") != name or not str(meta.get("description") or "").strip():
        problems.append(f"{where}/SKILL.md: front matter needs name: {name} and a description")
        return None
    tools = ((meta.get("metadata") or {}).get("adk_additional_tools")) or []
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        problems.append(f"{where}/SKILL.md: metadata.adk_additional_tools is a list of tool names")
        return None
    for tool in tools:
        if tool not in team_tools:
            problems.append(f"{where}/SKILL.md: tool {tool!r} is not in a tool group the team is given")
    return {"description": str(meta["description"]).strip(), "tools": tools, "files": files}


def load(
    teams_dir: Path, env: str, teams: dict[str, Any], team_tools: dict[str, set[str]], globals_: set[str] | None
) -> Loaded:
    """Every team's context folder under `teams_dir` (env/<env>/teams/), checked."""
    out = Loaded()
    if not teams_dir.is_dir():
        return out
    if globals_ is None:
        out.warnings.append("skills/ not found next to config/: names of extended global skills are not checked")
    for folder in sorted(p for p in teams_dir.iterdir() if p.is_dir()):
        team, base = folder.name, f"env/{env}/teams/{folder.name}"
        if team not in teams:
            out.problems.append(f"{base}/: no team {team!r}")
            continue
        context: dict[str, Any] = {"instructions": None, "extensions": {}, "templates": {}, "skills": {}}
        size = skills_size = 0
        for entry in sorted(folder.iterdir()):
            where = f"{base}/{entry.name}"
            if entry.name == "instructions.md" and entry.is_file():
                context["instructions"] = _text(entry, where, out.problems)
            elif entry.name == "templates" and entry.is_dir():
                for path in sorted(entry.iterdir()):
                    kind, at = path.stem, f"{where}/{path.name}"
                    if path.suffix != ".md" or kind not in TEMPLATES or not path.is_file():
                        out.problems.append(f"{at}: templates are feature.md, design.md and plan.md")
                        continue
                    text = _text(path, at, out.problems)
                    if text is None:
                        continue
                    missing = [h.strip("| ") for h in TEMPLATES[kind] if not _has(text, h)]
                    if missing:
                        out.problems.append(f"{at}: keep what the skill's rules need: {', '.join(missing)}")
                        continue
                    context["templates"][kind] = text
            elif entry.name == "skills" and entry.is_dir():
                for path in sorted(entry.iterdir()):
                    at = f"{where}/{path.name}"
                    if path.is_dir():
                        found = _skill(team, path, at, team_tools.get(team, set()), out.problems)
                        if found:
                            context["skills"][path.name] = found
                            skills_size += sum(len(t.encode("utf-8")) for t in found["files"].values())
                    elif path.suffix == ".md":
                        extended = path.stem
                        if extended in NOT_EXTENDABLE:
                            out.problems.append(f"{at}: {extended} is global and cannot be extended by a team")
                        elif globals_ is not None and extended not in globals_:
                            out.problems.append(f"{at}: names no global skill (a new skill is a folder with SKILL.md)")
                        else:
                            text = _text(path, at, out.problems)
                            if text is not None:
                                context["extensions"][extended] = text
                    else:
                        out.problems.append(f"{at}: a skill extension (<global skill>.md) or a team skill folder")
            else:
                out.problems.append(f"{where}: not part of a team's context (instructions.md, skills/, templates/)")
        size = sum(
            len(t.encode("utf-8"))
            for t in [context["instructions"] or "", *context["extensions"].values(), *context["templates"].values()]
        )
        if size > MAX_TEAM:
            out.problems.append(f"{base}/: instructions, extensions and templates exceed {MAX_TEAM // 1024} KiB")
        if skills_size > MAX_TEAM_SKILLS:
            out.problems.append(f"{base}/skills/: the team's skills exceed {MAX_TEAM_SKILLS // 1024} KiB")
        out.contexts[team] = context
    return out
