"""Start-of-run checks: program availability and shell working-directory fidelity."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from .util import log, own_group, resolve


def _resolve_one(prog: str) -> str | None:
    try:
        return resolve([prog])[0]
    except FileNotFoundError:
        return None


def _shell_probe(bash_path: str) -> list[str]:
    """Return failure messages (empty on success) for the shell cwd check."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        (tmp / ".orch-preflight").touch()
        r = subprocess.run(
            [bash_path, "-lc", "test -f .orch-preflight"],
            cwd=tmp,
            capture_output=True,
            **own_group(),
        )
        if r.returncode != 0:
            return [f"bash: ignores working directory (probe dir: {tmpdir!r})"]
    return []


def shell_check(cfg) -> None:  # noqa: ARG001  cfg reserved for future use
    """Resolve bash and git; verify that bash honours the process working directory.

    Called by cmd_approve (bash and git only).
    Prints all failures and raises SystemExit(2) if any check fails.
    """
    failures: list[str] = []
    bash_path: str | None = None

    for prog in ("bash", "git"):
        resolved = _resolve_one(prog)
        if resolved is None:
            failures.append(f"{prog}: not found on PATH")
        elif prog == "bash":
            bash_path = resolved

    if bash_path:
        log(f"preflight: bash is {bash_path}")
        failures.extend(_shell_probe(bash_path))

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
    to_check: dict[str, str] = {"bd": "bd", "git": "git", "bash": "bash"}

    # cmd[0] for every tool referenced by a configured role.
    tool_first_role: dict[str, str] = {}
    for role_name, role_cfg in cfg.roles.items():
        tool_name = role_cfg.get("tool", "")
        if not tool_name or tool_name in tool_first_role:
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

    # Resolve each program; track bash for the probe.
    bash_path: str | None = None
    for prog, label in to_check.items():
        resolved = _resolve_one(prog)
        if resolved is None:
            failures.append(f"{prog}: not found on PATH ({label})")
        else:
            if prog == "bash":
                bash_path = resolved
            if label.startswith("tool:") and Path(resolved).suffix.lower() in (".cmd", ".bat"):
                log(
                    f"preflight: warning: {label} resolves to {resolved!r},"
                    " a .cmd/.bat shim; the untrusted prompt reaches it through"
                    " cmd.exe batch-argument rules"
                    " (mitigated by Python 3.11.9+/3.12.3+ unsafe-argument rejection)"
                )

    if bash_path:
        log(f"preflight: bash is {bash_path}")
        failures.extend(_shell_probe(bash_path))

    if failures:
        for msg in failures:
            print(f"preflight: {msg}")
        raise SystemExit(2)
