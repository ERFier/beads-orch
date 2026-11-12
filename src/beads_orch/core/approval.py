"""Approval rules, risk factors and decisions over diff stats; pure (ADR-0168)."""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Literal

from .text import clean_text

Mode = bool | Literal["policy"]


RULES = (
    "label",
    "path",
    "diff-size",
    "adr-dir",
    "security-dir",
    "schemas-dir",
    "orch-toml",
    "loaded-file",
    "gate-definition",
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


SUMMARY_NO_TOOL = "no available tool (provider paused)"


@dataclass(frozen=True)
class FileStat:
    path: str  # repo-relative POSIX path
    lines: int  # added + deleted; 0 for a binary file
    binary: bool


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


def _numstat(text: str) -> tuple[FileStat, ...]:
    """Parse `git diff --numstat -z --no-renames` output; anything else is an InputsError."""
    if not text:
        return ()
    bad = InputsError("git diff output not understood")
    if not text.endswith("\0"):
        raise bad
    stats = []
    for rec in text.split("\0")[:-1]:
        parts = rec.split("\t", 2)
        if len(parts) != 3 or not parts[2]:
            raise bad
        added, deleted, path = parts
        if added == "-" and deleted == "-":
            stats.append(FileStat(path, 0, True))
            continue
        # the length cap keeps int() clear of CPython's max-str-digits ValueError
        if not all(0 < len(c) <= 20 and c.isascii() and c.isdigit() for c in (added, deleted)):
            raise bad
        stats.append(FileStat(path, int(added) + int(deleted), False))
    return tuple(sorted(stats, key=lambda s: s.path))


_OBJECT_ID = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


def _count(entry: dict, name: str) -> int:
    v = entry.get(name)
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def _seen(entry: object) -> frozenset[str]:
    """The policy labels recorded for a ticket; any invalid value reads as empty."""
    v = entry.get("policy_labels_seen") if isinstance(entry, Mapping) else None
    if isinstance(v, list | tuple) and all(isinstance(n, str) for n in v):
        return frozenset(v)
    return frozenset()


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


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _valid(e: object) -> bool:
    if not isinstance(e, dict) or not _is_int(e.get("v")) or e["v"] != 1:
        return False
    fp = e.get("fingerprint")
    rules, contribs = e.get("rules"), e.get("contributions")
    return (
        isinstance(e.get("human"), bool)
        and (e.get("score") is None or _is_int(e["score"]))
        and _is_int(e.get("threshold"))
        and isinstance(rules, list)
        and all(isinstance(r, str) for r in rules)
        and isinstance(contribs, list)
        and all(
            isinstance(c, (list, tuple)) and len(c) == 2 and isinstance(c[0], str) and _is_int(c[1])
            for c in contribs
        )
        and isinstance(fp, dict)
        and isinstance(fp.get("tip"), str)
        and isinstance(fp.get("config"), str)
        and (e.get("error") is None or isinstance(e["error"], str))
    )


def _from_entry(entry: dict) -> Decision:
    return Decision(
        human=entry["human"],
        score=entry["score"],
        threshold=entry["threshold"],
        rules=tuple(entry["rules"]),
        contributions=tuple((n, p) for n, p in entry["contributions"]),
        error=entry.get("error"),
    )


def _plain(value: Any) -> Any:
    """A record's read-only value as plain dicts and lists, safe to change."""
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def clean(text: str) -> str:
    """Make text safe for a terminal: keep newlines, tabs become spaces, drop CR, mask the rest."""
    return clean_text(text)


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
