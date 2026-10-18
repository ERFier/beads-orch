"""Start-of-run checks, run on the doctor check registry (ADR-0023 D2).

`check` runs the built-in doctor checks `programs` and `gate-shell`, `shell_check` git and
`gate-shell`; a `fail` line is printed as `preflight: <message>` and ends in SystemExit(2).
"""

from __future__ import annotations

import subprocess  # noqa: F401 - tests patch preflight.subprocess.run (same module object)

from . import doctor
from .doctor import resolve_gate_shell  # noqa: F401 - kept for callers and tests
from .util import log

_resolve_one = doctor.resolve_program


def _run(cfg, only: tuple[str, ...]) -> list[str]:
    """Run the named built-in checks; log warnings and the gate-shell ok line, return fails."""
    failures: list[str] = []
    if only == ("gate-shell",):  # needs the gate shell only, so a minimal cfg is enough
        ctx = doctor.Context(cfg=cfg, config_error=None, repos=(), tools=())
    else:
        ctx = doctor.make_context(cfg)
    for line in doctor.run(ctx, only=only):
        if line.status == "fail":
            failures.append(line.message)
        elif line.status == "warn":
            log(f"preflight: warning: {line.message}")
        elif line.check == "gate-shell":
            log(f"preflight: {line.message}")
    return failures


def _check_gate_shell(cfg) -> list[str]:
    """Resolve and probe the configured gate shell; return failure messages."""
    return _run(cfg, ("gate-shell",))


def _finish(failures: list[str]) -> None:
    if failures:
        for msg in failures:
            print(f"preflight: {msg}")
        raise SystemExit(2)


def shell_check(cfg) -> None:
    """Resolve git and the gate shell; verify that the shell honours the working directory.

    Called by cmd_approve (gate shell and git only).
    Prints all failures and raises SystemExit(2) if any check fails.
    """
    failures: list[str] = []
    if doctor.resolve_program("git") is None:
        failures.append("git: not found on PATH")
    failures.extend(_check_gate_shell(cfg))
    _finish(failures)


def check(cfg) -> None:
    """Resolve all programs needed by the configured roles and verify the shell.

    Prints all failures and raises SystemExit(2) if any check fails.
    """
    _finish(_run(cfg, ("programs", "gate-shell")))
