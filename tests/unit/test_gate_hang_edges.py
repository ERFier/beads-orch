"""REQ-538/539/540 edge cases of the hang check: fake /proc tree, fake clock, no process."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from beads_orch.adapters import gatephases
from beads_orch.platform import config, util

TICK = 100.0  # SC_CLK_TCK assumed by the fake stat lines


def stat_line(pid: int, pgrp: int, ticks: int, comm: str = "gate") -> str:
    # fields after ")": state ppid pgrp session tty tpgid flags minflt cminflt majflt cmajflt
    # utime stime cutime cstime ...
    rest = f"S 1 {pgrp} {pgrp} 0 -1 0 0 0 0 0 {ticks} 0 0 0 20 0 1 0 1 1 1"
    return f"{pid} ({comm}) {rest}\n"


def put(root: Path, pid: int, pgrp: int, ticks: int, comm: str = "gate") -> None:
    d = root / str(pid)
    d.mkdir(exist_ok=True)
    (d / "stat").write_text(stat_line(pid, pgrp, ticks, comm))
    (d / "statm").write_text("10 5 0 0 0 0 0\n")


class World:
    def __init__(self, cpu_at, start=0.0):
        self.t = start
        self.cpu_at = cpu_at

    def scan(self):
        return self.cpu_at(self.t)

    def clock(self):
        return self.t


def drive(world, watch, until, step=1):
    while world.t < until:
        world.t += step
        try:
            watch.check()
        except util.GateHung as e:
            return e
    return None


def make(world, *, idle=60, factor=2.0, estimate=None, started=0.0):
    return gatephases.HangWatch(idle, factor, estimate, started, world.scan, world.clock)


# ------------------------------------------------------------------ the group scan


@pytest.mark.req("REQ-539")
def test_req539_only_the_gate_group_is_scanned(tmp_path, monkeypatch):
    """A child in another group (setsid) never counts, even while it burns CPU."""
    monkeypatch.setattr(util.os, "sysconf", lambda name: 4096 if name == "SC_PAGE_SIZE" else TICK)
    put(tmp_path, 100, 100, 0)  # the gate's own leader
    put(tmp_path, 101, 100, 0)  # its child, same group
    put(tmp_path, 200, 200, 0)  # forked into another group / session
    (tmp_path / "self").mkdir()  # not a pid
    ticks = {"foreign": 0}

    def scan():
        put(tmp_path, 200, 200, ticks["foreign"])
        got = util.group_scan(100, tmp_path)
        assert got is not None
        assert sorted(got[1]) == [100, 101]
        return got[1]

    world = World(lambda t: (ticks.update(foreign=int(t * TICK)), scan())[1])
    hung = drive(world, make(world), 400)
    assert hung is not None  # the foreign process used a full CPU the whole time


@pytest.mark.req("REQ-539")
def test_req539_malformed_and_vanishing_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(util.os, "sysconf", lambda name: 4096 if name == "SC_PAGE_SIZE" else TICK)
    put(tmp_path, 100, 100, 250)
    put(tmp_path, 101, 100, 0, comm="a) S 9 (b")  # ")" inside the command name
    (tmp_path / "102").mkdir()  # vanished: no stat at all
    (tmp_path / "103").mkdir()
    (tmp_path / "103" / "stat").write_text("103 (x")  # truncated
    (tmp_path / "104").mkdir()
    (tmp_path / "104" / "stat").write_text(stat_line(104, 100, 0))  # statm vanished
    (tmp_path / "105").mkdir()
    (tmp_path / "105" / "stat").write_text("105 (x) S 1 abc\n")  # non-numeric group
    (tmp_path / "105" / "statm").write_text("1 1\n")
    (tmp_path / "106").mkdir()
    (tmp_path / "106" / "stat").write_bytes(b"\xff\xfe\x00 (\xff) S 1 100 100\n")
    (tmp_path / "106" / "statm").write_text("1 1\n")
    (tmp_path / "107").mkdir()
    (tmp_path / "107" / "stat").write_text("107 (x) S 1 100 100 0 0 0 0 0 0 0 zz yy 0 0\n")
    (tmp_path / "107" / "statm").write_text("1 1\n")
    got = util.group_scan(100, tmp_path)
    assert got is not None
    assert got[1][100] == 2.5
    assert all(isinstance(v, float) and v >= 0 for v in got[1].values())
    assert 102 not in got[1] and 103 not in got[1] and 104 not in got[1] and 105 not in got[1]


# ------------------------------------------------------------------ the watch


@pytest.mark.req("REQ-539")
def test_req539_failed_first_scan_turns_the_check_off():
    answers = iter([None, {1: 0.0}, {1: 0.0}])
    world = World(lambda t: next(answers, {1: 0.0}))
    watch = make(world)
    assert drive(world, watch, 5000) is None
    assert watch.idle_max_s is None


@pytest.mark.req("REQ-539")
def test_req539_a_later_failed_scan_turns_the_check_off():
    # ADR-0108 D7: after one good scan, a failed scan disables the check for the run
    world = World(lambda t: {1: 0.0} if t != 10 else None)
    hung = drive(world, make(world, idle=60), 400)
    assert hung is None


@pytest.mark.req("REQ-539")
def test_req539_pid_reuse_is_never_negative_growth():
    # pid 1 had 50 s of CPU, then a new process takes the pid with 2 s: total never drops
    totals = []
    world = World(lambda t: {1: 50.0 + t} if t <= 10 else {1: 2.0 + (t - 11) * 0.5})
    watch = make(world, idle=60)
    while world.t < 200:
        world.t += 1
        watch.check()  # busy at 0.5 s/s: never hung
        totals.append(watch._total)
    assert totals == sorted(totals)
    assert watch.idle_max_s is not None and watch.idle_max_s < 5


@pytest.mark.req("REQ-539")
def test_req539_pid_reuse_counts_as_new():
    # the old process had 50 s; at t=40 a new process with the same pid shows 30 s and then
    # stays put: its 30 s are new CPU use, so every 60 s window up to t=100 is not quiet
    seen = {"after_swap": 0}

    def cpu(t):
        if t >= 40:
            seen["after_swap"] += 1
        return {1: 50.0} if t < 40 else {1: 30.0}

    world = World(cpu)
    hung = drive(world, make(world, idle=60), 90)
    assert seen["after_swap"] > 0
    assert hung is None


@pytest.mark.req("REQ-539")
@pytest.mark.parametrize(("rate", "hung"), [(0.0099, True), (0.0101, False), (0.0, True)])
def test_req539_the_one_percent_threshold(rate, hung):
    # just below and just above 1 % of one CPU
    world = World(lambda t: {1: t * rate})
    got = drive(world, make(world, idle=60), 300)
    assert (got is not None) is hung


@pytest.mark.req("REQ-539")
def test_req539_exactly_one_percent_is_busy():
    # exactly 1.0 CPU s in every 100 s window (a step each 100 s): not below the threshold
    world = World(lambda t: {1: float(t // 100)})
    assert drive(world, make(world, idle=100), 1000) is None


@pytest.mark.req("REQ-539")
def test_req539_admission_wait_is_not_run_time():
    # the gate was admitted at t=1000 (it waited 1000 s); quiet from the start, estimate 100
    world = World(lambda t: {1: 0.0}, start=1000.0)
    hung = drive(world, make(world, idle=60, estimate=100.0, started=1000.0), 2000)
    assert hung is not None and 200 <= hung.after_s < 300  # 2 x estimate, not 2 x 1000 ahead
    world2 = World(lambda t: {1: 0.0}, start=1000.0)
    early = drive(world2, make(world2, idle=60, estimate=100.0, started=0.0), 1100)
    assert early is not None and early.after_s <= 1100  # counting the wait would stop it at once


@pytest.mark.req("REQ-538")
def test_req538_factor_is_a_float():
    def run(factor):
        world = World(lambda t: {1: 0.0})
        return drive(world, make(world, idle=60, factor=factor, estimate=100.0), 1000)

    one_and_a_half = run(1.5)
    two_and_a_half = run(2.5)
    assert one_and_a_half is not None and 150 <= one_and_a_half.after_s < 250
    assert two_and_a_half is not None and 250 <= two_and_a_half.after_s < 350
    assert isinstance(config.DEFAULT_GATE_HANG_FACTOR, (int, float))


@pytest.mark.req("REQ-540")
def test_req540_idle_max_is_the_longest_quiet_stretch():
    world = World(lambda t: {1: float(t if t < 20 else 20 if t < 50 else t - 30)})
    watch = make(world, idle=600)
    assert drive(world, watch, 100) is None
    assert watch.idle_max_s is not None and 28 <= watch.idle_max_s <= 31


@pytest.mark.req("REQ-539")
def test_req539_the_watch_raises_only_gate_hung():
    rng = random.Random(538)  # noqa: S311 - a seeded test sequence
    values = [None, {}, {1: 0.0}, {1: 5.0, 2: 1e9}, {3: 0.0, 1: 1.0}, {2**22: 0.25}]
    for _ in range(40):
        seq = [rng.choice(values) for _ in range(300)]
        world = World(lambda t, seq=seq: seq[int(t) % len(seq)])
        watch = make(world, idle=60, estimate=rng.choice([None, 10.0]))
        try:
            drive(world, watch, 300)
        except util.GateHung:
            raise AssertionError("drive returns GateHung") from None


@pytest.mark.req("REQ-539")
def test_req539_check_after_the_group_exited_is_not_a_hang():
    """util.sh checks once more after the gate exited; an empty group is gone, not idle.

    Regression of a flake: a busy gate that ended more than idle_s after the last sample was read
    as idle by that final check.
    """
    samples = [(0.0, {1: 0.0}), (1.0, {1: 1.0}), (2.05, {1: 2.05}), (3.1, {})]
    world = World(lambda t: dict(samples)[t])
    watch = gatephases.HangWatch(1, 1.0, None, 0.0, world.scan, world.clock)
    for t, _ in samples:
        world.t = t
        watch.check()


# ------------------------------------------------------- the no-progress rule (beads-orch-tyxhq)


def make_progress(world, progress, *, idle=60, estimate=10.0):
    return gatephases.HangWatch(
        idle, 2.0, estimate, 0.0, world.scan, world.clock, progress=progress
    )


@pytest.mark.req("REQ-539")
@pytest.mark.parametrize(
    ("rate", "growing", "progress", "hung"),
    [
        (0.03, False, True, True),  # 3 % of one CPU, silent: hung
        (0.15, False, True, True),  # 15 % (six idle workers), silent: hung
        (0.15, True, True, False),  # same CPU, output grows inside the window
        (1.0, False, True, False),  # a silent but busy gate
        (0.15, False, False, False),  # no progress source: only the 1 % rule
    ],
)
def test_req539_quiet_tree_without_output_is_hung(rate, growing, progress, hung):
    world = World(lambda t: {1: t * rate})
    count = (lambda: int(world.t)) if growing else (lambda: 7)
    watch = make_progress(world, count if progress else None)
    got = drive(world, watch, 300)
    assert (got is not None) is hung
    if hung:
        assert got is not None and got.idle_s >= 60
