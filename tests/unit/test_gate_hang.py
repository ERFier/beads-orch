"""REQ-539: HangWatch with a fake scan and a fake clock (no process, no waiting)."""

from __future__ import annotations

import pytest

from beads_orch.adapters import gatephases
from beads_orch.app import gate as gates
from beads_orch.platform import util


class World:
    def __init__(self, cpu_at):
        self.t = 0.0
        self.cpu_at = cpu_at  # t -> {pid: cpu seconds} | None

    def scan(self):
        return self.cpu_at(self.t)

    def clock(self):
        return self.t


def drive(world, watch, until, step=1):
    """Check once per fake second; return the GateHung raised, or None."""
    while world.t < until:
        world.t += step
        try:
            watch.check()
        except util.GateHung as e:
            return e
    return None


def make(world, *, idle=600, factor=2.0, estimate=287.0):
    return gatephases.HangWatch(idle, factor, estimate, 0.0, world.scan, world.clock)


@pytest.mark.req("REQ-539")
def test_req539_hung_attempt_gate():
    world = World(lambda t: {1: min(t, 300.0)})
    hung = drive(world, make(world), 1000)
    assert hung is not None and hung.idle_s >= 600 and hung.after_s < 1000
    assert hung.after_s >= 574 + 600 - 300  # past 2 x estimate and a full quiet window


@pytest.mark.req("REQ-539")
def test_req539_busy_gate():
    world = World(lambda t: {1: t})
    watch = make(world)
    assert drive(world, watch, 3 * 287) is None
    assert watch.idle_max_s == 0


@pytest.mark.req("REQ-539")
def test_req539_quiet_before_the_multiple():
    world = World(lambda t: {1: 100.0 if t < 100 else 100.0 + max(0.0, t - 900)})
    assert drive(world, make(world, estimate=2000.0), 1500) is None
    # the quiet stretch was 100..900 s
    watch = make(world, estimate=2000.0)
    world.t = 0
    drive(world, watch, 1500)
    assert watch.idle_max_s is not None and watch.idle_max_s >= 790


@pytest.mark.req("REQ-539")
@pytest.mark.parametrize("mode", ["idle0", "none"])
def test_req539_check_off(mode):
    world = World(lambda t: None if mode == "none" else {1: 0.0})
    watch = make(world, idle=0 if mode == "idle0" else 60, estimate=None)
    assert drive(world, watch, 5000) is None
    assert watch.idle_max_s is None


@pytest.mark.req("REQ-539")
def test_req539_no_estimate_only_the_stretch_counts():
    world = World(lambda t: {1: min(t, 100.0)})
    watch = make(world, idle=120, estimate=None)
    hung = drive(world, watch, 1000)
    assert hung is not None and 200 <= hung.after_s <= 225


@pytest.mark.req("REQ-539")
def test_req539_growth_with_appearing_and_leaving_processes():
    # Busy processes come and go: a leaving one adds nothing, a new one counts whole.
    def cpu(t):
        n = int(t)
        return {n: float(t - n) + 5.0, n + 1: 3.0}  # a new pid every second, 3 s of CPU each

    world = World(cpu)
    assert drive(world, make(world, idle=60, estimate=None), 300) is None
    # a leaving process whose CPU falls out of the sum is not negative growth
    world2 = World(lambda t: {1: 50.0, 2: 50.0} if t < 100 else {1: 50.0})
    hung = drive(world2, make(world2, idle=60, estimate=None), 400)
    assert hung is not None


# ---------------------------------------------------------------- REQ-540: the record of a hang


def _hung_gate(monkeypatch, tmp_path, *, hang=True):
    """Run an attempt gate of `app-7` whose process is reported hung by a stubbed `sh`."""
    import subprocess

    from beads_orch.adapters import gate as gate_adapter
    from beads_orch.app import gitops

    monkeypatch.setattr(gitops.C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {"timeout_s": 1800}, raising=False)
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(gitops.C, "tmp_root", None, raising=False)
    monkeypatch.setattr(gitops.C, "data", tmp_path / "data", raising=False)
    logged: list[str] = []
    monkeypatch.setattr(gate_adapter, "log", logged.append)

    def fake_sh(argv, **kw):
        if hang:
            raise util.GateHung(argv, 1800, idle_s=600, after_s=900)
        raise subprocess.TimeoutExpired(argv, 1800)

    monkeypatch.setattr(util, "sh", fake_sh)
    verdict = gates.run_gate("app", {"id": "app-7", "metadata": {"test": "true"}}, str(tmp_path))
    from beads_orch.platform import journal

    return verdict, logged, journal.read()


@pytest.mark.req("REQ-540")
def test_req540_hung_gate_recorded(monkeypatch, tmp_path):
    (ok, why, kind), logged, lines = _hung_gate(monkeypatch, tmp_path)
    assert (ok, kind) == (False, "code")
    assert why.startswith("Acceptance gate hung (")
    assert "no CPU for 600 s after 900 s (no estimate)" in why
    gate = [x for x in lines if x.get("type") == "gate"]
    assert len(gate) == 1 and gate[0]["ticket"] == "app-7" and gate[0]["stage"] == "attempt"
    assert gate[0]["outcome"] == "timeout"
    assert gate[0]["hang"] == {"idle_s": 600, "after_s": 900}
    assert any("gate hung: no CPU for 600 s after 900 s" in x for x in logged)


@pytest.mark.req("REQ-540")
def test_req540_older_lines(monkeypatch, tmp_path, capsys):
    """A plain timeout has neither field; readers treat such lines as before."""
    from argparse import Namespace

    from beads_orch.app.cli import metrics, status
    from beads_orch.platform import journal, progress

    (ok, why, kind), _, lines = _hung_gate(monkeypatch, tmp_path, hang=False)
    assert why.startswith("Acceptance gate timed out (") and (ok, kind) == (False, "code")
    gate = [x for x in lines if x.get("type") == "gate"]
    assert gate[0]["outcome"] == "timeout"
    assert "hang" not in gate[0] and "idle_max_s" not in gate[0]
    monkeypatch.setattr("beads_orch.app.cli.parser.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.checks.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.control.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.status.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.approve.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.questions.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: {})
    monkeypatch.setattr("beads_orch.adapters.specs.change_group", lambda repo, tid, cache, st: tid)
    monkeypatch.setattr(progress, "_estimates", None)
    assert progress.estimate("gate", "app", {"stage": "attempt", "outcome": "passed"}) is None
    metrics.cmd_metrics(Namespace(since=None, csv=None, tests=False))
    assert "Traceback" not in capsys.readouterr().out
    status.cmd_logs(Namespace(ticket="app-7", repo=None, last=False, run=None))
    assert "timeout" in capsys.readouterr().out
    assert journal.path().exists()


@pytest.mark.req("REQ-539")
def test_req539_rerun_past_its_bound_is_hung_even_when_busy():
    """A rerun with a usual 5 s that keeps using a little CPU is stopped at its bound."""
    world = World(lambda t: {1: t * 0.08})  # 8 % CPU: never quiet
    watch = gatephases.HangWatch(600, 2.0, 5.0, 0.0, world.scan, world.clock, rerun=True)
    hung = drive(world, watch, 1000)
    assert hung is not None and hung.after_s == gatephases.RERUN_BOUND_FLOOR_S + 1
    first = gatephases.HangWatch(600, 2.0, 5.0, 0.0, world.scan, world.clock)
    world.t = 0
    assert drive(world, first, 1000) is None  # the first run keeps the CPU rule only
