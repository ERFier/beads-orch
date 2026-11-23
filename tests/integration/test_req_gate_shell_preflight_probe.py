"""REQ-33 case that runs the gate shell probe of `app.preflight` itself (home: dispatch).

Split from test_req_gate_shell_preflight.py (REQ-761): the probe starts a real process, so it
stays in `tests/integration`; the in-process REQ-33 cases moved to
`tests/unit/test_req_gate_shell_preflight.py`.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from beads_orch.app import preflight

pytestmark = pytest.mark.component("dispatch")

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="symlinked shell is POSIX only")


@POSIX
def test_req33_probe_failure_names_configured_program(tmp_path, capsys):
    liar = tmp_path / "liar"
    liar.write_text("#!/bin/sh\nexit 1\n")
    liar.chmod(0o755)
    with pytest.raises(SystemExit) as e:
        preflight.shell_check(SimpleNamespace(gate_shell=[str(liar), "-c"]))
    assert e.value.code == 2
    assert f"gate shell {liar}: ignores working directory" in capsys.readouterr().out
