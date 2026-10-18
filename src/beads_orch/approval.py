"""Merge approval policy (ADR-0024): data classes, constants, path classifiers, display helpers.

Standard library only. The functions here are pure: no I/O, no processes, no agent output.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

Mode = bool | Literal["policy"]

RULES = (
    "label",
    "path",
    "diff-size",
    "adr-dir",
    "security-dir",
    "schemas-dir",
    "orch-toml",
    "inputs-unavailable",
)
FACTORS = (
    "labels",
    "paths",
    "contract-files",
    "dependency-manifest",
    "diff-size",
    "review-rounds",
    "send-backs",
    "flaky-gate",
    "untested-code",
)

MANIFESTS = (
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "requirements*.txt",
    "Pipfile",
    "Pipfile.lock",
    "poetry.lock",
    "uv.lock",
    "package.json",
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "go.mod",
    "go.sum",
    "Cargo.toml",
    "Cargo.lock",
    "Gemfile",
    "Gemfile.lock",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "composer.json",
    "composer.lock",
)
TEST_DIRS = ("tests", "test", "__tests__", "spec", "specs")
TEST_FILES = ("test_*", "*_test.*", "*.test.*", "*.spec.*", "*Test.*", "*Tests.*", "conftest.py")
CODE_SUFFIXES = (
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".kts",
    ".scala",
    ".c",
    ".h",
    ".cc",
    ".cpp",
    ".hpp",
    ".cs",
    ".rb",
    ".php",
    ".swift",
    ".sh",
    ".bash",
    ".ps1",
    ".sql",
)

SUMMARY_MAX = 4000
GIT_TIMEOUT = 60
WEIGHTS = {
    "labels": 40,
    "paths": 30,
    "contract-files": 25,
    "dependency-manifest": 20,
    "diff-size-lines": 25,
    "diff-size-max": 30,
    "review-rounds-each": 5,
    "review-rounds-max": 15,
    "send-backs-each": 10,
    "send-backs-max": 20,
    "flaky-gate": 10,
    "untested-code": 10,
}


@dataclass(frozen=True)
class Unit:
    db: str
    id: str  # the ticket, or the change's epic
    kind: str  # "ticket" | "change"
    branch: str  # the ticket's feature branch, or the change's integration branch
    tickets: tuple[str, ...]  # ticket: (id,); change: the epic, then its tickets (Decision 5)


@dataclass(frozen=True)
class Policy:
    threshold: int
    labels: tuple[str, ...]
    paths: tuple[str, ...]
    max_diff_lines: int
    # (rule, dir) for adr-dir, security-dir, schemas-dir; non-empty dirs only
    contract_dirs: tuple[tuple[str, str], ...]
    # "orch.toml", plus the loaded orch.toml's repo-relative path if inside the repo
    config_files: tuple[str, ...]


@dataclass(frozen=True)
class FileStat:
    path: str  # repo-relative POSIX path
    lines: int  # added + deleted; 0 for a binary file
    binary: bool


@dataclass(frozen=True)
class Inputs:
    tip: str  # commit of refs/heads/<unit.branch>
    merge_base: str  # git merge-base of base and tip
    labels: frozenset[str]  # union over unit.tickets
    files: tuple[FileStat, ...]  # sorted by path
    review_rounds: int  # sum over unit.tickets
    sendbacks: int  # sum over unit.tickets
    flaky: bool  # any flaky_gates > 0 over unit.tickets


@dataclass(frozen=True)
class Decision:
    human: bool
    score: int | None  # None when the inputs could not be gathered
    threshold: int
    rules: tuple[str, ...]  # matched rules as printed, in RULES order
    contributions: tuple[tuple[str, int], ...]  # factors with points > 0, largest first
    error: str | None = None


class InputsError(Exception):
    """An input could not be gathered; the message is orch's own short text."""


def _norm_dir(d: str) -> str:
    if d.startswith("./"):
        d = d[2:]
    return d.rstrip("/") if d.endswith("/") else d


def _in_dir(path: str, d: str) -> bool:
    d = _norm_dir(d)
    if not d:
        return False
    return path == d or path.startswith(d + "/")


def _is_manifest(path: str) -> bool:
    name = PurePosixPath(path).name
    return any(fnmatch.fnmatchcase(name, p) for p in MANIFESTS)


def _is_test(path: str) -> bool:
    p = PurePosixPath(path)
    if any(seg in TEST_DIRS for seg in p.parts[:-1]):
        return True
    return any(fnmatch.fnmatchcase(p.name, pat) for pat in TEST_FILES)


def _is_code(path: str) -> bool:
    return not _is_test(path) and PurePosixPath(path).suffix.lower() in CODE_SUFFIXES


def clean(text: str) -> str:
    """Make text safe for a terminal: keep newlines, tabs become spaces, drop CR, mask the rest."""
    out = []
    for c in text:
        if c == "\n":
            out.append(c)
        elif c == "\t":
            out.append(" ")
        elif c == "\r":
            continue
        else:
            out.append(c if c.isprintable() else "?")
    return "".join(out)


def decision_text(entry: dict) -> str:
    """One display line for a stored decision entry (ADR-0024 Decision 7)."""
    error = entry.get("error")
    if error:
        e = clean(str(error))
        return f"score unavailable ({e}); rules: inputs-unavailable:{e}"
    rules = ", ".join(clean(str(r)) for r in entry.get("rules") or ()) or "none"
    text = f"score {entry.get('score')}/{entry.get('threshold')}; rules: {rules}"
    top = [f"{clean(str(n))} {p}" for n, p in (entry.get("contributions") or ())[:3]]
    if top:
        text += "; top: " + ", ".join(top)
    return text
