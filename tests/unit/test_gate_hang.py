"""REQ-539: HangWatch with a fake scan and a fake clock (no process, no waiting)."""

from __future__ import annotations

import pytest

from beads_orch import gatephases, util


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
