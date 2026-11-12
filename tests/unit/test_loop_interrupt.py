"""The SIGINT handler never waits for a lock the interrupted main thread may hold."""

from __future__ import annotations

import signal
import sys
import threading

from beads_orch.app.loop import run
from tests.unit.test_loop_stalled_ticket import world  # noqa: F401

HANG_DEADLINE_S = 30  # catches a hang; not a duration assertion


def test_interrupt_handler_returns_while_the_wake_lock_is_held(world, monkeypatch, capfd):  # noqa: F811
    rows, st, runs, logs, behaviour = world
    events: list[threading.Event] = []
    real_event = threading.Event

    def make_event():
        ev = real_event()
        if sys._getframe(1).f_code.co_name == "run":  # only the one `run` creates: `_wake`
            events.append(ev)
        return ev

    monkeypatch.setattr(threading, "Event", make_event)
    returned: list[bool] = []

    def run_a(i, s):
        wake = events[0]  # the loop's `_wake`
        handler = signal.getsignal(signal.SIGINT)
        with wake._cond:  # type: ignore[attr-defined]  # the lock `set` and `clear` take
            t = threading.Thread(target=handler, args=(signal.SIGINT, None))
            t.start()
            t.join(HANG_DEADLINE_S)
            returned.append(not t.is_alive())
        t.join()
        rows["a-1"]["status"] = "closed"

    behaviour["a-1"] = run_a
    behaviour["a-2"] = lambda i, s: rows["a-2"].update(status="closed")
    run.run(once=True)
    assert returned == [True]
    assert capfd.readouterr().out.rstrip().endswith("stopping after a-1")
    assert runs == ["a-1"]
