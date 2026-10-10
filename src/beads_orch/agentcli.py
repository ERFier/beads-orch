"""Agent callback commands defined by ADR-0007."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from . import cli, hooks, util
from .config import C
from .gitops import RESULT_NAME

SUBCOMMANDS = ("ask", "backlog", "result")
OUTSIDE_RUN = (
    "orch-agent is only available inside agent runs started by orch; "
    "humans use `orch ask` or `orch backlog`."
)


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


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="orch-agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    cli.add_ask_args(sub.add_parser("ask"))
    cli.add_backlog_args(sub.add_parser("backlog"))
    x = sub.add_parser("result")
    x.add_argument("--status")
    x.add_argument("--summary")
    return p


def result_target(cwd: Path) -> Path:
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
    target = result_target(Path.cwd())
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
        else:
            C.load(Path(os.environ["ORCH_AGENT_CONFIG"]))
            hooks.load_plugins()
            if a.cmd == "ask":
                cli.cmd_ask(a)
            else:
                cli.cmd_backlog(a)
    except InputError as e:
        print(f"orch-agent {a.cmd}: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
