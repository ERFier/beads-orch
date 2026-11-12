"""REQ-725: `orch` keeps every command, option and help text through the move of `cli`.

The snapshot `cli_help_snapshot.json` was recorded from develop before legacy-dissolution P2-13
moved `cli` into `app/cli/`. Each entry is the help text of one parser (the top level and every
subcommand, at any depth) at a fixed width. Rewrite it with
`python tests/unit/test_cli_help_snapshot.py --write` only for an intended change of the CLI.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SNAPSHOT = Path(__file__).with_name("cli_help_snapshot.json")
WIDTH = "100"


def _parser() -> argparse.ArgumentParser:
    import ast
    import importlib

    import beads_orch

    # `python -m beads_orch` runs __main__.py, which calls main() when imported: read which
    # module it takes `main` from instead, and build that module's parser.
    entry = Path(beads_orch.__file__).with_name("__main__.py")
    found = next(
        n
        for n in ast.walk(ast.parse(entry.read_text(encoding="utf-8")))
        if isinstance(n, ast.ImportFrom) and any(a.name == "main" for a in n.names)
    )
    module = importlib.import_module(f"beads_orch.{found.module}")
    main = importlib.import_module(module.main.__module__)
    return main.build_parser()


def help_texts() -> dict[str, str]:
    """`prog path` -> help text, for the top-level parser and every subparser."""
    old = os.environ.get("COLUMNS")
    os.environ["COLUMNS"] = WIDTH
    try:
        out: dict[str, str] = {}
        stack = [("orch", _parser())]
        while stack:
            path, parser = stack.pop()
            out[path] = parser.format_help()
            for action in parser._actions:
                if isinstance(action, argparse._SubParsersAction):
                    for name, sub in action.choices.items():
                        stack.append((f"{path} {name}", sub))
        return dict(sorted(out.items()))
    finally:
        if old is None:
            os.environ.pop("COLUMNS", None)
        else:
            os.environ["COLUMNS"] = old


def test_req725_every_help_text_is_unchanged():
    recorded = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    now = help_texts()
    assert sorted(now) == sorted(recorded), "commands added or removed"
    changed = [path for path in recorded if now[path] != recorded[path]]
    assert changed == [], f"help text changed: {changed}"


def test_req725_the_snapshot_covers_the_subcommands():
    recorded = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert len(recorded) > 50 and "orch run" in recorded and "orch pipeline pause" in recorded


if __name__ == "__main__" and sys.argv[1:] == ["--write"]:
    SNAPSHOT.write_text(json.dumps(help_texts(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
