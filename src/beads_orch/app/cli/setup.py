"""The orch setup commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import json
import os
import string
import sys
from importlib import resources
from pathlib import Path

from ...platform import hooks, util
from ...platform.config import (
    CONFIG_NAME,
    C,
)
from ...platform.util import git
from ..readmodel import find_db
from .common import _DECISION_SOURCES, _SPEC_GLOB_DIR


def agent_db(a):
    db = getattr(a, "db", None) or os.environ.get("ORCH_DB")
    if not db and getattr(a, "blocks", None):
        db = find_db(a.blocks)
    if not db and getattr(a, "from_", None):
        db = find_db(a.from_)
    if db not in C.repos:
        sys.exit("Unknown database. Pass --db <repo> (set automatically in dispatcher runs).")
    return db


def toml_str(value: str) -> str:
    """Render value as a quoted TOML basic string.

    Escapes backslash and double-quote; rejects control characters.
    Returns the value including its surrounding double quotes.
    """
    for c in value:
        if ord(c) < 0x20 or ord(c) == 0x7F:
            raise ValueError(f"Control character in value: {value!r}")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + escaped + '"'


def detect_base_branch(cwd: Path) -> tuple[str, bool]:
    """Return (branch, detected). detected=False means the main fallback was used."""
    for name in ("develop", "main", "master"):
        r = git("rev-parse", "--verify", "--quiet", f"refs/heads/{name}", cwd=cwd, check=False)
        if r.returncode == 0:
            return (name, True)
    r = git("symbolic-ref", "--short", "-q", "HEAD", cwd=cwd, check=False)
    if r.returncode == 0 and r.stdout.strip():
        rh = git("rev-parse", "--verify", "HEAD", cwd=cwd, check=False)
        if rh.returncode == 0:
            return (r.stdout.strip(), True)
    return ("main", False)


def detect_gate(cwd: Path) -> tuple[str, bool]:
    """Return (test_command, detected). detected=False means no marker matched."""
    pyproject = cwd / "pyproject.toml"
    if pyproject.exists() and "ruff" in pyproject.read_text(encoding="utf-8"):
        return ("ruff check . && ruff format --check . && pytest", True)
    if (cwd / ".pre-commit-config.yaml").exists():
        return ("pre-commit run --all-files", True)
    if _npm_test_script(cwd / "package.json"):
        return ("npm test", True)
    if (cwd / "go.mod").exists():
        return ("go test ./...", True)
    if (cwd / "Cargo.toml").exists():
        return ("cargo test", True)
    if (cwd / "pom.xml").exists():
        return ("mvn -B test", True)
    if (cwd / "build.gradle").exists() or (cwd / "build.gradle.kts").exists():
        return ("./gradlew test" if (cwd / "gradlew").exists() else "gradle test", True)
    if pyproject.exists():
        return ("pytest", True)
    return ("", False)


def _npm_test_script(path: Path) -> bool:
    """Return whether a bounded package.json contains a usable scripts.test entry."""
    try:
        if not path.is_file() or path.stat().st_size > 1_048_576:
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return False
        scripts = data.get("scripts")
        if not isinstance(scripts, dict):
            return False
        test_script = scripts.get("test")
        return (
            isinstance(test_script, str)
            and bool(test_script.strip())
            and "no test specified" not in test_script
        )
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return False


def detect_inventory(cwd: Path) -> dict:
    """Return what `orch init` detects in cwd; writes nothing, starts no process but git."""
    base, base_ok = detect_base_branch(cwd)
    gate, gate_ok = detect_gate(cwd)
    spec_formats: list[str] = []
    if (cwd / "openspec").is_dir():
        spec_formats.append("openspec")
    specs_dir = cwd / _SPEC_GLOB_DIR
    if (cwd / ".specify").is_dir() or (
        specs_dir.is_dir() and any(d.joinpath("spec.md").is_file() for d in specs_dir.iterdir())
    ):
        spec_formats.append("speckit")
    programs = sorted(
        {s.probe_program for s in hooks.STRATEGIES.values() if s.probe_program is not None}
    )
    return {
        "base_branch": {"value": base, "detected": base_ok},
        "test_command": {"value": gate, "detected": gate_ok},
        "beads": (cwd / ".beads").is_dir(),
        "spec_formats": spec_formats,
        "decision_sources": [d for d in _DECISION_SOURCES if (cwd / d).exists()],
        "agent_programs": {p: util.program_path(p) is not None for p in programs},
    }


def cmd_init(a):
    detect, as_json = getattr(a, "detect", False), getattr(a, "json", False)
    if detect and as_json:
        print(json.dumps(detect_inventory(Path.cwd()), indent=2))
        return
    if detect or as_json:
        print("orch init: --detect and --json go together", file=sys.stderr)
        raise SystemExit(2)
    target = Path.cwd() / CONFIG_NAME
    if target.exists() and not a.force:
        sys.exit(f"{target} exists; use --force to overwrite.")

    def _read_template(name: str) -> str:
        return resources.files("beads_orch").joinpath("templates", name).read_text(encoding="utf-8")

    if getattr(a, "workspace", False):
        target.write_text(_read_template("orch-workspace.toml"), encoding="utf-8")
    else:
        name = Path.cwd().name
        base, base_ok = detect_base_branch(Path.cwd())
        gate, gate_ok = detect_gate(Path.cwd())
        tmpl = string.Template(_read_template("orch.toml"))
        target.write_text(
            tmpl.substitute(
                repo=toml_str(name), base_branch=toml_str(base), test_command=toml_str(gate)
            ),
            encoding="utf-8",
        )
    gi = Path.cwd() / ".gitignore"
    lines = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    if ".orchestra/" not in lines:
        gi.write_text("\n".join([*lines, ".orchestra/"]) + "\n", encoding="utf-8")
    if getattr(a, "workspace", False):
        print(
            f"Wrote {target} (multi-repo workspace template)."
            " Edit [workspace] and [repos], then run `bd init` in every repo."
        )
    else:
        print(f"Initialised {name!r} as a single-repo workspace.")
        print(f"  base_branch:  {base}")
        print(f"  test_command: {gate or '(not detected)'}")
        if not base_ok:
            print(f"Warning: could not detect the base branch, using {base!r}.")
        if not gate_ok:
            print("Hint: set test_command in orch.toml.")
        else:
            print(
                "Hint: write JUnit XML into $ORCH_GATE_REPORT for orch metrics --tests "
                'and test budgets; see docs/extending.md "Gates in other languages".'
            )
        print("Tip: for a multi-repo workspace, use `orch init --workspace`.")
