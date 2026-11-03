"""Agent callback commands defined by ADR-0007."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from . import cli, hooks, util
from .config import C, ConfigError
from .gitops import RESULT_NAME

SUBCOMMANDS = ("ask", "backlog", "ids", "result")
OUTSIDE_RUN = (
    "orch-agent is only available inside agent runs started by orch; "
    "humans use `orch ask` or `orch backlog`."
)
ASK_TEXT_KEYS: dict[str, type] = {"question": str, "context": str, "option": list, "suggest": str}
BACKLOG_TEXT_KEYS: dict[str, type] = {
    "title": str,
    "details": str,
    "files": tuple,
    "affects": tuple,
}


class InputError(Exception):
    """Invalid agent command input."""


def json_error(e: json.JSONDecodeError) -> str:
    excerpt = e.doc[max(0, e.pos - 20) : e.pos + 20]
    return f"{e.msg} (line {e.lineno} column {e.colno}): {excerpt!r}"


def read_stdin_object(sub: str, required_flag: str) -> dict[str, object]:
    """Read a UTF-8 JSON object from stdin, raising InputError on invalid input."""
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise InputError(f"stdin is not valid UTF-8 (byte {e.start})") from e
    if not raw.strip():
        raise InputError(f"stdin is empty; expected a JSON object or {required_flag}")
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as e:
        raise InputError("stdin is not valid JSON: " + json_error(e)) from e
    if not isinstance(obj, dict):
        kind = (
            "null"
            if obj is None
            else "boolean"
            if isinstance(obj, bool)
            else "array"
            if isinstance(obj, list)
            else "string"
            if isinstance(obj, str)
            else "number"
        )
        raise InputError(f"stdin must be a JSON object, got {kind}")
    return obj


def check_encodable(key: str, s: str) -> None:
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        raise InputError(f'"{key}" contains a character that cannot be passed on') from None
    if "\x00" in s:
        raise InputError(f'"{key}" contains a character that cannot be passed on')


def free_text_from_stdin(sub: str, a: argparse.Namespace) -> None:
    """Fill the free-text attributes of ask/backlog from stdin or defaults (ADR-0008)."""
    keys, req = (ASK_TEXT_KEYS, "question") if sub == "ask" else (BACKLOG_TEXT_KEYS, "title")
    flag = "--" + req

    def default(k: str) -> object:
        return [] if keys[k] is list else None if keys[k] is tuple else ""

    if getattr(a, req) is not None:
        for k in keys:
            if getattr(a, k) is None:
                setattr(a, k, default(k))
        return
    if sys.stdin is None or sys.stdin.isatty():
        raise InputError(f"{flag} is required, or pipe a JSON object on stdin")
    given = [f"--{k}" for k in keys if k != req and getattr(a, k) is not None]
    if given:
        raise InputError(
            "free text must come either from stdin or from options, not both: " + ", ".join(given)
        )
    obj = read_stdin_object(sub, flag)
    unknown = sorted(set(obj) - set(keys))
    if unknown:
        raise InputError(
            "unknown key(s) on stdin: "
            + ", ".join(repr(k)[:40] for k in unknown)
            + "; allowed: "
            + ", ".join(keys)
        )
    if req in obj and not isinstance(obj[req], str):
        raise InputError(f'"{req}" must be a string')
    if not str(obj.get(req, "")).strip():
        raise InputError(f'stdin needs a non-empty "{req}"')
    for k, kind in keys.items():
        if k not in obj:
            continue
        v = obj[k]
        if kind is list or kind is tuple:
            if not isinstance(v, list) or not all(isinstance(o, str) for o in v):
                raise InputError(f'"{k}" must be an array of strings')
            for n, o in enumerate(v, 1):
                if kind is list and "=" not in o:
                    raise InputError(f'"{k}" element {n} must look like "K=text"')
                check_encodable(k, o)
        else:
            if not isinstance(v, str):
                raise InputError(f'"{k}" must be a string')
            check_encodable(k, v)
    for k in keys:
        setattr(a, k, obj[k] if k in obj else default(k))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="orch-agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    cli.add_ask_args(sub.add_parser("ask"), free_text_required=False)
    cli.add_backlog_args(sub.add_parser("backlog"), free_text_required=False)
    cli.add_ids_args(sub.add_parser("ids"))
    x = sub.add_parser("result")
    x.add_argument("--status")
    x.add_argument("--summary")
    return p


def result_target(cwd: Path, env: Mapping[str, str] = os.environ) -> Path:
    """ORCH_RESULT_FILE when set (checked, ValueError naming it), else the git top-level rule."""
    v = env.get("ORCH_RESULT_FILE")
    if v:
        p = Path(v)
        if not p.is_absolute():
            raise ValueError("ORCH_RESULT_FILE is not absolute")
        if p.name != RESULT_NAME:
            raise ValueError(f"ORCH_RESULT_FILE does not name {RESULT_NAME}")
        if not p.parent.is_dir():
            raise ValueError("ORCH_RESULT_FILE names a missing directory")
        return p
    try:
        r = util.git("rev-parse", "--show-toplevel", cwd=cwd, check=False)
        if r.returncode == 0:
            cwd = Path(r.stdout.strip())
    except OSError:
        pass
    return cwd / RESULT_NAME


def write_result(obj: dict, target: Path) -> None:
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=".orch-result.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False))
        os.replace(name, target)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def cmd_result(a):
    if a.status is not None:
        obj = {"status": a.status}
        if a.summary is not None:
            obj["summary"] = a.summary
    else:
        if a.summary is not None:
            raise InputError("--summary needs --status, or pipe a JSON object on stdin")
        if sys.stdin.isatty():
            raise InputError("--status is required, or pipe a JSON object on stdin")
        obj = read_stdin_object("result", "--status")
    if "status" not in obj:
        raise InputError('"status" is required')
    if not isinstance(obj["status"], str):
        raise InputError('"status" must be a string')
    dep = obj.get("depends_on")
    if "depends_on" in obj and not (isinstance(dep, list) and all(isinstance(x, str) for x in dep)):
        raise InputError('"depends_on" must be a list of strings')
    try:
        target = result_target(Path.cwd())
    except ValueError as e:
        raise InputError(str(e)) from None
    write_result(obj, target)
    print(f"result written to {target}")


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = build_parser().parse_args(argv)
    if not os.environ.get("ORCH_AGENT_CONFIG"):
        print(OUTSIDE_RUN, file=sys.stderr)
        sys.exit(2)
    try:
        if a.cmd == "result":
            cmd_result(a)
        elif a.cmd == "ids":
            C.load(Path(os.environ["ORCH_AGENT_CONFIG"]))
            hooks.load_plugins()
            a.repo = os.environ.get("ORCH_DB") or ""
            a.owner = os.environ.get("ORCH_TICKET") or "unknown"
            cli.cmd_ids(a)
        else:
            free_text_from_stdin(a.cmd, a)
            C.load(Path(os.environ["ORCH_AGENT_CONFIG"]))
            hooks.load_plugins()
            if a.cmd == "ask":
                cli.cmd_ask(a)
            else:
                cli.cmd_backlog(a)
    except (InputError, ConfigError) as e:
        print(f"orch-agent {a.cmd}: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
