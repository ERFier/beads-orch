"""`orch reqs`: read, index and split the requirement files below a security directory.

Files only, no `bd` call, no commit. Writes go through `write_files`, which refuses any path
that resolves outside the security directory (ADR-0177 Decisions 3, 4, 5, 9; R-216).
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..core import itemdocs
from ..core.itemdocs import REQ, SplitError
from ..platform import hooks
from ..platform.config import repo_path

_ID = re.compile(r"REQ-\d+")
_FILE = re.compile(r"REQ-\d+\.md")
_FIXED_FILES = frozenset({"README.md", "notes/history.md", f"../{REQ.single_file}"})
_LINK = re.compile(r"^\[(.*)\]\(REQ-\d+\.md\)$")


def security_dir(cfg: Any, db: str) -> Path:
    """The security directory of the repo: the path `orch ids` scans for it."""
    return repo_path(db) / cfg.repos[db]["security_dir"]


def folder_of(sec: Path) -> Path:
    return sec / REQ.folder


def is_folder_layout(sec: Path) -> bool:
    return (folder_of(sec) / "README.md").is_file()


def is_id(text: str) -> bool:
    return _ID.fullmatch(text) is not None


def read_text(path: Path) -> str:
    """The file's text, or "" when it does not exist."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def read_register(sec: Path) -> str:
    return read_text(folder_of(sec) / "README.md")


def read_risks(sec: Path) -> str:
    return read_text(sec / "risk-register.md")


def read_single(sec: Path) -> str:
    return read_text(sec / REQ.single_file)


def item_files(sec: Path) -> list[Path]:
    """The requirement files of the folder, by name; only names of the form REQ-<n>.md."""
    folder = folder_of(sec)
    if not folder.is_dir():
        return []
    return sorted(
        p
        for p in folder.iterdir()
        if _FILE.fullmatch(p.name) and p.is_file() and not p.is_symlink()
    )


def read_items(sec: Path) -> tuple[dict[str, itemdocs.Item], list[str]]:
    """(file name -> Item, problems naming the files that do not parse)."""
    items: dict[str, itemdocs.Item] = {}
    problems: list[str] = []
    for path in item_files(sec):
        try:
            items[path.name] = itemdocs.parse_item(REQ, path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            problems.append(f"{path.name}: {exc}")
    return items, problems


_MOVED_CLASSES = frozenset({"spec", "merged", "obsolete"})


def moved_lines(register: str, items: Mapping[str, itemdocs.Item]) -> list[str]:
    """The register lines of moved ids (spec, merged, obsolete) that have no file.

    Rows of other classes without a file are not kept: the register check reports them.
    """
    have = {item.id for item in items.values()}
    out: list[str] = []
    for line in register.splitlines():
        parsed = itemdocs.parse_register(line)
        if parsed and parsed[0][0] not in have and parsed[0][1] in _MOVED_CLASSES:
            out.append(line)
    return out


def expected_register(sec: Path) -> tuple[str, list[str]]:
    """(the register the files and moved lines give, problems of unreadable files)."""
    items, problems = read_items(sec)
    register = read_register(sec)
    text = itemdocs.render_register(REQ, items.values(), moved_lines(register, items))
    return text, problems


def check_problems(sec: Path) -> list[str]:
    """Every problem of the folder layout: register differences and item file checks."""
    expected, problems = expected_register(sec)
    register = read_register(sec)
    items, _ = read_items(sec)
    problems += itemdocs.check_register(expected, register)
    problems += itemdocs.check(REQ, items, register.splitlines(), read_risks(sec))
    return problems


def register_rows(sec: Path) -> list[str]:
    """The register lines of the repo in either layout, as written."""
    if is_folder_layout(sec):
        return [line for line in read_register(sec).splitlines() if itemdocs.parse_register(line)]
    rows: list[str] = []
    try:
        tables = itemdocs.locate_tables(REQ, read_single(sec))
    except SplitError:
        return rows
    rows += [f"| {' | '.join(cells)} |" for cells in tables.index_rows]
    rows += [line.strip() for line, _ in tables.req_rows]
    return rows


def row_class(line: str) -> str:
    parsed = itemdocs.parse_register(line)
    if parsed:
        return parsed[0][1]
    return "security" if line.lstrip().startswith("| **REQ-") else ""


def row_id(line: str) -> str:
    parsed = itemdocs.parse_register(line)
    if parsed:
        return parsed[0][0]
    m = re.match(r"^\|\s*\*\*(REQ-\d+)\*\*", line)
    return m.group(1) if m else ""


def row_title(line: str) -> str:
    parsed = itemdocs.parse_register(line)
    if not parsed:
        return line
    where = parsed[0][2]
    m = _LINK.match(where)
    return re.sub(r"\\(.)", r"\1", m.group(1)) if m else where


def split_files(sec: Path) -> dict[str, str]:
    """The files `orch reqs split` writes, relative to `sec`; raises SplitError."""
    single = read_single(sec)
    if not single:
        raise SplitError(f"{sec / REQ.single_file}: no such file")
    out: dict[str, str] = {}
    for name, content in itemdocs.split_single(REQ, single, read_risks(sec)).items():
        if not (_FILE.fullmatch(name) or name in _FIXED_FILES):
            raise SplitError(f"{name!r}: not a file name of the requirement folder")
        out[posixpath.normpath(f"{REQ.folder}/{name}")] = content
    return out


def write_files(sec: Path, files: Mapping[str, str]) -> None:
    """Write `files` (relative path -> text) below `sec`, refusing any path outside it.

    A path whose existing component below `sec` is a symlink is refused too (R-216), so a
    committed link cannot redirect a write. Nothing is written when one path is refused.
    """
    root = sec.resolve()
    targets: list[tuple[Path, str]] = []
    for name, text in files.items():
        target = (root / name).resolve()
        if root not in target.parents:
            raise ValueError(f"{name!r}: path outside {sec}")
        cur = root
        for part in Path(name).parts:
            cur = cur / part
            if cur.is_symlink():
                raise ValueError(f"{name!r}: symlink below {sec}, not written")
        targets.append((target, text))
    for target, text in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


hooks.register_feature(
    hooks.Feature(
        "security-requirements",
        since="0.66.0",
        keys=(),
        commands=("reqs",),
        docs="docs/guide/how/security-requirements.md",
        default_on=True,
        summary="one file per security requirement with a generated register, and orch reqs",
    ),
    module=__name__,
)
