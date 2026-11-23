"""REQ-539/REQ-540: the dispatcher ends a quiet gate and spares one that writes phase lines.

orch runs as a subprocess; a sitecustomize.py on PYTHONPATH injects controlled CPU sampling (about
10 % of one CPU for every live pid of the gate's group), a window of WINDOW_S seconds and a small
estimate, since orch.toml validation keeps gate_hang_idle_s >= 60.
"""

from __future__ import annotations

import json
import os
import subprocess
import time

import pytest

from tests.e2e.test_flow import _readme_ticket, _state_ticket

pytestmark = [
    pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="needs /proc"),
    pytest.mark.component("gate"),
]

WINDOW_S = 4

SAMPLING = """\
import os, time
from beads_orch.adapters import gatephases
from beads_orch.platform import util

_init = gatephases.HangWatch.__init__
_real_scan = util.current_group_cpu


def _init_patched(self, idle_s, factor, estimate, started, scan, *a, **k):
    t0 = time.monotonic()

    def scan10():
        real = _real_scan()
        if not real:
            return real
        grown = 0.1 * (time.monotonic() - t0)  # 10 % of one CPU in total
        return {1: grown}  # one steady pid: forks of the gate add no CPU

    _init(self, int(os.environ["ORCH_TEST_HANG_WINDOW"]), 1.0, 0.1, started, scan10, *a, **k)


gatephases.HangWatch.__init__ = _init_patched
"""


@pytest.fixture
def sampling(tmp_path, monkeypatch):
    rec = tmp_path / "sampler"
    rec.mkdir()
    (rec / "sitecustomize.py").write_text(SAMPLING, encoding="utf-8")
    monkeypatch.setenv("ORCH_TEST_HANG_WINDOW", str(WINDOW_S))
    monkeypatch.setenv("PYTHONPATH", f"{rec}{os.pathsep}{os.environ['PYTHONPATH']}")


def _gate_lines(ws):
    f = ws.sys / ".orchestra" / "runs.jsonl"
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []
    return [r for r in rows if r.get("type") == "gate"]


def _alive(pid: int) -> bool:
    out = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True).stdout
    return out.strip() not in (b"", b"Z")


@pytest.mark.req("REQ-539", "REQ-540")
def test_req539_silent_gate_with_trivial_cpu_is_stopped_with_a_hang_result(
    workspace, sampling, tmp_path
):
    ws = workspace()
    mark = tmp_path / "pid"
    tid = _readme_ticket(ws, f"echo start; echo $$ > {mark}; sleep 60")
    started = time.monotonic()
    ws.orch("run", "--max", "1")
    assert time.monotonic() - started < 50  # stopped by the watch, not by the 60 s sleep
    gates = _gate_lines(ws)
    assert gates, "no gate journal line"
    assert gates[-1]["outcome"] == "timeout"
    assert gates[-1]["hang"]["idle_s"] >= WINDOW_S
    assert "after_s" in gates[-1]["hang"]
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["attempts"] >= 1  # a code failure, not a hold for a human
    assert "needs-human" not in ws.issues("csaf-toolkit")[tid]["labels"]
    assert "gate hung" in "\n".join(st["history"]).lower()
    pid = int(mark.read_text())
    for _ in range(50):
        if not _alive(pid):
            break
        time.sleep(0.1)
    else:
        pytest.fail("the hung gate's process survived")


@pytest.mark.req("REQ-539", "REQ-540")
def test_req539_gate_writing_phase_lines_without_output_is_not_stopped(workspace, sampling):
    ws = workspace()
    n = 3 * WINDOW_S
    script = (
        f'for i in $(seq 1 {n}); do echo "begin p$i" >> "$ORCH_GATE_PHASES"; '
        f'echo "end p$i 0" >> "$ORCH_GATE_PHASES"; sleep 1; done'
    )
    tid = _readme_ticket(ws, script)
    ws.orch("run", "--max", "1")
    gates = _gate_lines(ws)
    assert gates
    assert gates[-1]["outcome"] == "passed"
    assert "hang" not in gates[-1] or gates[-1]["hang"] is None
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert not st or st["attempts"] == 0
