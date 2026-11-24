"""REQ-33 cases of `app.preflight` that need no process (moved from the e2e tier, REQ-761).

The probe that runs a real shell is in tests/integration/test_req_gate_shell_preflight_probe.py.
"""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

from beads_orch.app import preflight

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="symlinked shell is POSIX only")


@POSIX
def test_req33_d_probe_argv_is_resolved_shell_plus_configured_args(monkeypatch):
    calls = []

    def spy(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(preflight.subprocess, "run", spy)
    cfg = SimpleNamespace(gate_shell=["bash", "--norc", "-c"])
    preflight.shell_check(cfg)
    resolved = preflight.resolve_gate_shell(cfg.gate_shell)
    assert resolved and os.path.isabs(resolved)
    assert calls == [[resolved, "--norc", "-c", "test -f .orch-preflight"]]


@POSIX
def test_req33_path_shell_must_be_executable_file(tmp_path):
    f = tmp_path / "sh"
    f.write_text("#!/bin/sh\n")
    f.chmod(0o644)
    assert preflight.resolve_gate_shell([str(f), "-c"]) is None
    assert preflight.resolve_gate_shell([str(tmp_path), "-c"]) is None
    f.chmod(0o755)
    assert preflight.resolve_gate_shell([str(f), "-c"]) == str(f)
