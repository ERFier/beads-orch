"""Agent skills: the bundled set, workspace overrides and installation (ADR-0091)."""

from __future__ import annotations

import os
import stat
import tempfile
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

MAX_SKILL_BYTES = 1024 * 1024
TARGET_DIRS = {"claude": ".claude", "agents": ".agents"}


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    text: str
    source: str  # "bundled" or the override path


def front_matter(text: str) -> dict[str, str]:
    """The `key: value` lines between a leading `---` line and the next `---` line."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return out
        key, sep, value = line.partition(":")
        if sep and key.strip() and not key.startswith((" ", "\t")):
            out[key.strip()] = value.strip()
    return {}  # never closed


def _skill(text: str, source: str) -> Skill | None:
    fm = front_matter(text)
    name, desc = fm.get("name"), fm.get("description")
    if not name or not desc:
        return None
    return Skill(name, desc, text, source)


def bundled() -> list[Skill]:
    root = resources.files("beads_orch").joinpath("skills")
    found = []
    for d in sorted(root.iterdir(), key=lambda p: p.name):
        f = d.joinpath("SKILL.md")
        if d.is_dir() and f.is_file():
            skill = _skill(f.read_text(encoding="utf-8"), "bundled")
            if skill and skill.name == d.name:
                found.append(skill)
    return found


def _read_override(path: Path) -> tuple[str | None, str]:
    """The text of an override file, or (None, why it is skipped); (None, "") if absent."""
    try:
        st = path.lstat()
    except OSError:
        return None, ""
    if not stat.S_ISREG(st.st_mode):
        return None, "not a regular file"
    if st.st_size > MAX_SKILL_BYTES:
        return None, f"larger than {MAX_SKILL_BYTES} bytes"
    try:
        return path.read_text(encoding="utf-8"), ""
    except (OSError, UnicodeDecodeError):
        return None, "unreadable"


def _unsafe(name: str) -> bool:
    return name.startswith(".") or "/" in name or "\\" in name


def resolved(skills_dir: Path | None = None) -> tuple[list[Skill], list[str]]:
    """Bundled skills, replaced or extended by `<skills_dir>/<name>/SKILL.md`; plus messages."""
    skills = {s.name: s for s in bundled()}
    messages: list[str] = []
    if skills_dir is not None and skills_dir.is_dir():
        for d in sorted(skills_dir.iterdir(), key=lambda p: p.name):
            path = d / "SKILL.md"
            if d.is_symlink() or not d.is_dir():
                continue
            if _unsafe(d.name):
                messages.append(f"skipped {path}: unsafe folder name {d.name!r}")
                continue
            text, why = _read_override(path)
            if text is None:
                if why:
                    messages.append(f"skipped {path}: {why}")
                continue
            fm = front_matter(text)
            if fm.get("name") != d.name:
                messages.append(
                    f"skipped {path}: folder {d.name!r} but front matter name "
                    f"{fm.get('name', '')!r}"
                )
                continue
            if _unsafe(fm["name"]):
                messages.append(f"skipped {path}: unsafe name {fm['name']!r}")
                continue
            skill = _skill(text, str(path))
            if skill is None:
                messages.append(f"skipped {path}: front matter has no description")
                continue
            skills[skill.name] = skill
    return [skills[n] for n in sorted(skills)], messages


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".SKILL.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def install(
    dest: Path, skills: list[Skill], targets: tuple[str, ...], force: bool, check: bool
) -> list[tuple[Path, str]]:
    """Write each skill under the targets; states: written, unchanged, differs, missing."""
    results: list[tuple[Path, str]] = []
    for target in targets:
        for s in skills:
            path = dest / TARGET_DIRS[target] / "skills" / s.name / "SKILL.md"
            if path.is_symlink():
                if check or not force:
                    results.append((path, "differs"))
                    continue
            elif path.exists() and not path.is_file():
                results.append((path, "differs"))
                continue
            elif not path.exists():
                if check:
                    results.append((path, "missing"))
                    continue
            else:
                try:
                    same = path.read_bytes() == s.text.encode("utf-8")
                except OSError:
                    same = False
                if same:
                    results.append((path, "unchanged"))
                    continue
                if check or not force:
                    results.append((path, "differs"))
                    continue
            _write(path, s.text)
            results.append((path, "written"))
    return results
