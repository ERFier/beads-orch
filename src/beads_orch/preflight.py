"""Start-of-run checks: program availability and shell working-directory fidelity."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from .config import role_tools
from .util import log, own_group, resolve


def _resolve_one(prog: str) -> str | None:
    try:
        path = resolve([prog])[0]
    except FileNotFoundError:
        return None
    if os.path.dirname(prog) and not (Path(path).is_file() and os.access(path, os.X_OK)):
        return None
    return path


def resolve_gate_shell(gate_shell: list[str]) -> str | None:
    """Resolve gate_shell[0]: by PATH when it has no directory part, else as an executable file."""
    prog = gate_shell[0]
    if os.path.dirname(prog):
        path = Path(prog)
        return str(path) if path.is_file() and os.access(prog, os.X_OK) else None
    return _resolve_one(prog)


def _shell_probe(argv: list[str]) -> list[str]:
    """Return failure messages (empty on success) for the shell cwd check."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        (tmp / ".orch-preflight").touch()
        r = subprocess.run(
            [*argv, "test -f .orch-preflight"],
            cwd=tmp,
            capture_output=True,
            **own_group(),
        )
        if r.returncode != 0:
            return [f"gate shell {argv[0]}: ignores working directory (probe dir: {tmpdir!r})"]
    return []


def _check_gate_shell(cfg) -> list[str]:
    """Resolve and probe the configured gate shell; return failure messages."""
    resolved = resolve_gate_shell(cfg.gate_shell)
    if resolved is None:
        return [f"gate shell {cfg.gate_shell[0]}: not found"]
    log(f"preflight: gate shell is {resolved}")
    return _shell_probe([resolved, *cfg.gate_shell[1:]])


def shell_check(cfg) -> None:
    """Resolve git and the gate shell; verify that the shell honours the working directory.

    Called by cmd_approve (gate shell and git only).
    Prints all failures and raises SystemExit(2) if any check fails.
    """
    failures: list[str] = []

    if _resolve_one("git") is None:
        failures.append("git: not found on PATH")
    failures.extend(_check_gate_shell(cfg))

    if failures:
        for msg in failures:
            print(f"preflight: {msg}")
        raise SystemExit(2)


def check(cfg) -> None:
    """Resolve all programs needed by the configured roles and verify the shell.

    Prints all failures and raises SystemExit(2) if any check fails.
    """
    failures: list[str] = []

    # (program -> description) — dict preserves insertion order; first entry wins on dup.
    to_check: dict[str, str] = {"bd": "bd", "git": "git"}

    # cmd[0] for every tool referenced by a configured role.
    tool_first_role: dict[str, str] = {}
    for role_name, role_cfg in cfg.roles.items():
        for tool_name in role_tools(role_cfg):
            if tool_name in tool_first_role:
                continue
            tool_first_role[tool_name] = role_name
            cmd = cfg.tools.get(tool_name, {}).get("cmd", [])
            if cmd and cmd[0] and cmd[0] not in to_check:
                to_check[cmd[0]] = f"tool:{tool_name}, role:{role_name}"

    # First word of openspec_archive / openspec_validate for each repo.
    for db, repo_cfg in cfg.repos.items():
        for field in ("openspec_archive", "openspec_validate"):
            val = repo_cfg.get(field, "")
            if not val:
                continue
            words = val.split()
            if words and words[0] not in to_check:
                to_check[words[0]] = f"{field} in {db}"

    # Resolve each program.
    for prog, label in to_check.items():
        resolved = _resolve_one(prog)
        if resolved is None:
            failures.append(f"{prog}: not found on PATH ({label})")
        else:
            if label.startswith("tool:") and Path(resolved).suffix.lower() in (".cmd", ".bat"):
                log(
                    f"preflight: warning: {label} resolves to {resolved!r},"
                    " a .cmd/.bat shim; the untrusted prompt reaches it through"
                    " cmd.exe batch-argument rules"
                    " (mitigated by Python 3.11.9+/3.12.3+ unsafe-argument rejection)"
                )

    failures.extend(_check_gate_shell(cfg))

    if failures:
        for msg in failures:
            print(f"preflight: {msg}")
        raise SystemExit(2)
