"""`orch reqs`: look up, index and split the requirement files (ADR-0177)."""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import unicodedata
from pathlib import Path
from typing import Any

from ...core.itemdocs import REQ, SplitError
from ...core.text import one_line
from ...platform.config import C, find_config
from .. import reqs
from .common import PATH_ARGUMENTS


def _clean(text: str) -> str:
    """The text without control characters other than newline and tab (R-216)."""
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) != "Cc")


def _out(text: str) -> None:
    sys.stdout.write(_clean(text if text.endswith("\n") else text + "\n"))


def _err(text: str) -> None:
    print(_clean(text), file=sys.stderr)


def _sec(a: argparse.Namespace) -> Path | None:
    """The security directory of `--dir` or `--repo` (default: the only repo), or None."""
    if a.dir:
        return Path(a.dir)
    repo = a.repo
    if repo is None and len(C.repos) == 1:
        repo = next(iter(C.repos))
    if repo is None:
        _err("orch reqs: --repo or --dir is needed in a workspace with several repos")
        return None
    if repo not in C.repos or not C.repos[repo].get("security_dir"):
        _err(f"orch reqs: unknown repo or no security_dir: {one_line(repo, 64)!r}")
        return None
    return reqs.security_dir(C, repo)


def _index(sec: Path, a: argparse.Namespace) -> int:
    if not reqs.is_folder_layout(sec):
        _err(f"orch reqs index: {reqs.folder_of(sec)} has no README.md; run orch reqs split")
        return 1
    expected, problems = reqs.expected_register(sec)
    if a.check:
        problems = reqs.check_problems(sec)
        for problem in problems:
            _err(problem)
        return 1 if problems else 0
    if a.write:
        reqs.write_files(sec, {f"{REQ.folder}/README.md": expected})
        for problem in problems:
            _err(problem)
        return 1 if problems else 0
    _out(expected)
    return 0


def _show(sec: Path, rid: str) -> int:
    path = reqs.folder_of(sec) / f"{rid}.md"
    if reqs.is_id(rid):
        if reqs.is_folder_layout(sec) and path.is_file() and not path.is_symlink():
            sys.stdout.write(_clean(path.read_text(encoding="utf-8")))
            return 0
        for line in reqs.register_rows(sec):
            if reqs.row_id(line) == rid:
                _out(line)
                return 0
    _err(f"orch reqs show: unknown id {one_line(rid, 40)!r}")
    return 1


def _list(sec: Path, a: argparse.Namespace) -> int:
    for line in reqs.register_rows(sec):
        if a.klass and reqs.row_class(line).lower() != a.klass.lower():
            continue
        if a.grep and a.grep.lower() not in line.lower():
            continue
        _out(line)
    return 0


def _split(sec: Path, force: bool) -> int:
    folder = reqs.folder_of(sec)
    if folder.exists() and not force:
        _err(f"orch reqs split: {folder} exists; use --force to overwrite")
        return 1
    try:
        files = reqs.split_files(sec)
    except SplitError as exc:
        _err(f"orch reqs split: {exc}")
        return 1
    reqs.write_files(sec, files)
    print(f"split into {folder}: {len(files)} files")
    return 0


def cmd_reqs(a: argparse.Namespace) -> int:
    sec = _sec(a)
    if sec is None:
        return 2
    try:
        if a.action == "index":
            return _index(sec, a)
        if a.action == "show":
            return _show(sec, a.id)
        if a.action == "list":
            return _list(sec, a)
        return _split(sec, a.force)
    except (OSError, ValueError) as exc:
        _err(f"orch reqs {a.action}: {exc}")
        return 1


def _register_ids(parsed_args: argparse.Namespace | None) -> dict[str, str]:
    """Id -> title of the register, for completion."""
    a = parsed_args
    sec = Path(a.dir) if a is not None and getattr(a, "dir", None) else None
    if sec is None:
        repo: str = getattr(a, "repo", None) or next(iter(C.repos))
        sec = reqs.security_dir(C, repo)
    return {
        reqs.row_id(line): reqs.row_title(line)
        for line in reqs.register_rows(sec)
        if reqs.row_id(line)
    }


def _complete_none(**_kw: object) -> dict[str, str]:
    return {}


def _complete_ids(
    prefix: str = "", parsed_args: argparse.Namespace | None = None, **_kw: object
) -> dict[str, str]:
    """Register ids with their titles; any error gives no words and prints nothing."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            if not (parsed_args is not None and getattr(parsed_args, "dir", None)):
                C.load(find_config(getattr(parsed_args, "config", None)))
            found = _register_ids(parsed_args)
    except (Exception, SystemExit):  # noqa: BLE001 - never fail a completion
        return {}
    return {i: _clean(t)[:80] for i, t in found.items() if i.startswith(prefix)}


def _complete_repos(
    prefix: str = "", parsed_args: argparse.Namespace | None = None, **_kw: object
) -> list[str]:
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            C.load(find_config(getattr(parsed_args, "config", None)))
            return sorted(db for db in C.repos if db.startswith(prefix))
    except (Exception, SystemExit):  # noqa: BLE001 - never fail a completion
        return []


class _DirAction(argparse.Action):
    """`--dir` names the security directory itself, so no workspace configuration is loaded."""

    def __call__(self, parser, namespace, values, option_string=None):  # type: ignore[no-untyped-def]
        setattr(namespace, self.dest, values)
        namespace.needs_config = False


def add_parser(sub: Any) -> None:
    x = sub.add_parser(
        "reqs", help="look up, index and split the security requirement files (REQ-<n>)"
    )
    where = x.add_subparsers(
        dest="action", required=True, metavar="ACTION", help="what to do with the requirements"
    )
    texts = {
        "index": "print the register of the requirement files (--write writes it, --check checks)",
        "show": "print one requirement file, or the register line of a moved id",
        "list": "print the register lines, filtered by --class and --grep",
        "split": "turn security-requirements.md into one file per requirement",
    }
    for name, text in texts.items():
        y = where.add_parser(name, help=text, description=text)
        group = y.add_mutually_exclusive_group()
        repo = group.add_argument("--repo", metavar="DB", help="the repo (default: the only one)")
        repo.completer = _complete_repos
        PATH_ARGUMENTS.add(
            group.add_argument(
                "--dir",
                metavar="DIR",
                action=_DirAction,
                help="a security directory instead of a repo (needs no orch.toml)",
            )
        )
        if name == "index":
            mode = y.add_mutually_exclusive_group()
            mode.add_argument("--write", action="store_true", help="write the register file")
            mode.add_argument(
                "--check", action="store_true", help="exit 1 and print each problem of the files"
            )
        elif name == "show":
            action = y.add_argument("id", metavar="ID", help="a requirement id such as REQ-49")
            action.completer = _complete_ids
        elif name == "list":
            for flag, kw in (
                ("--class", {"dest": "klass", "metavar": "CLASS", "help": "only this class"}),
                ("--grep", {"metavar": "TEXT", "help": "only lines with TEXT, any case"}),
            ):
                y.add_argument(flag, **kw).completer = _complete_none
        else:
            y.add_argument(
                "--force", action="store_true", help="overwrite an existing requirements folder"
            )
    x.set_defaults(f=cmd_reqs)
