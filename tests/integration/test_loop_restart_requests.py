"""Two pipelines that request a restart in one loop pass are both recovered (ADR-0026).

Split from test_pipeline_release: the behaviour is the loop's (pool, recovery, saved runs), so the
module is homed in `dispatch` and reaches the pipeline only through its contract modules.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import events, pool
from beads_orch.app import loop as loop_pkg
from beads_orch.app.loop import recovery
from beads_orch.app.loop import run as loop_run
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import hooks
from tests.pipeline_modules import having as pipeline_having
from tests.unit.test_loop_stalled_ticket import world  # noqa: F401 - the scheduler fixture

pytestmark = pytest.mark.component("dispatch")

WAIT_S = 30  # fails a hang; nothing is timed


@pytest.mark.parametrize("case", ["stop-before-exec", "exec-fails"])
def test_two_concurrent_restart_requests_are_both_recovered(
    world,  # noqa: F811
    monkeypatch,
    tmp_path,
    case,
):
    """Two real pipelines reach restart-self in one pass; both saved runs end recovered."""
    import copy
    import os
    import signal

    from beads_orch.platform.config import C

    rows, _st, _runs, _logs, _behaviour = world
    for r in rows.values():
        r["status"] = "closed"  # no ticket work: only the two pipeline jobs
    settings = tmp_path / "machine.toml"
    settings.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 2\n', encoding="utf-8"
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(settings))
    monkeypatch.setattr(C, "general", {"poll_s": 0.05}, raising=False)
    restart_self = hooks.STEP_KINDS[
        "restart-self"
    ]  # the built-in step, before the table is replaced
    cfg = {"steps": ["restart-self", "other"]}
    config = SimpleNamespace(pipelines={"p": cfg, "q": cfg})
    for mod in pipeline_having("C"):
        monkeypatch.setattr(mod, "C", config)
    first = [True]
    # both jobs enter restart-self together, once; the last to arrive ends the offering before
    # either job is released, so no tick is offered again while the ended jobs wait
    both_there = threading.Barrier(2, action=lambda: first.__setitem__(0, False))

    def restart_self_together(ctx):
        if first[0]:
            both_there.wait(WAIT_S)
        return restart_self(ctx)

    # both ticks are offered together; once they have met, no tick is offered again, so no
    # re-offered tick moves a run on while the ended jobs wait to be collected together
    monkeypatch.setattr(loop_run.pipeline, "pipeline_repos", lambda: ["p", "q"] if first[0] else [])
    for name in ("drop_orphans", "check_steps"):
        monkeypatch.setattr(loop_run.pipeline, name, lambda *a, **k: None, raising=False)
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    hooks.step_kind("restart-self", builtin=True)(restart_self_together)
    hooks.step_kind("other")(lambda ctx: pipeline.Outcome("done"))
    monkeypatch.setattr(events, "publish", lambda *evs: None)
    monkeypatch.setattr(beads, "open_issues", lambda db: [])
    monkeypatch.setattr(beads, "all_issues", lambda db: [])
    monkeypatch.setattr(pipeline, "note_tick", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(loop_run.pipeline, "note_tick", lambda *a, **k: None, raising=False)
    from beads_orch.store import state as state_store

    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    later = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=1)
    real_load, real_save = state_store.load_state, state_store.save_state
    for mod in ("order", "housekeeping", "merges", "jobs", "run", "recovery"):
        for name, real in (("load_state", real_load), ("save_state", real_save)):
            if hasattr(getattr(loop_pkg, mod), name):
                monkeypatch.setattr(f"beads_orch.app.loop.{mod}.{name}", real)
    seeded = real_load()
    for db in ("p", "q"):  # real runs at restart-self, installed, entered after this process began
        seeded.setdefault("pipeline", {})[db] = {
            "v": 1,
            "seen": [],
            "run": f"r-{db}",
            "steps": ["restart-self", "other"],
            "index": 0,
            "state": "running",
            "installed": True,
            "since": later.isoformat(timespec="seconds"),
        }
    real_save(seeded)
    saved: list[dict] = []  # the pipeline section of each save, written through the real store

    def recording(s):
        saved.append(copy.deepcopy(s.get("pipeline", {})))
        return real_save(s)

    for mod in ("jobs", "run", "recovery"):
        monkeypatch.setattr(f"beads_orch.app.loop.{mod}.save_state", recording)
    wait = pool.Pool.wait
    held_back: list = []
    execs: list[list[str]] = []
    state = {"stopped": False}

    def wait_for_both(self, timeout):
        held_back.extend(wait(self, timeout))
        if execs and case == "exec-fails" and not state["stopped"]:
            state["stopped"] = True
            signal.raise_signal(signal.SIGINT)  # the loop went on after the failure: end it now
        restarting = {j.db for j in held_back if isinstance(j.result, pipeline.Restart)}
        if restarting != {"p", "q"}:  # an extra tick job must not stand in for a restart
            return []
        ended, held_back[:] = list(held_back), []  # both ended jobs are collected together
        if case == "stop-before-exec":
            signal.raise_signal(signal.SIGINT)  # the stop arrives while the jobs are collected
        return ended

    monkeypatch.setattr(pool.Pool, "wait", wait_for_both)

    def refuse(path, argv):
        execs.append(argv)
        raise OSError("no exec")

    def lock(path):
        return lambda: None

    monkeypatch.setattr(os, "execv", refuse)
    monkeypatch.setattr(recovery, "_acquire_lock", lock)
    loop_run.run()
    assert len(execs) == (0 if case == "stop-before-exec" else 1)
    # both runs reached the exec with a pending mark before it was recovered
    assert [db for db in ("p", "q") if any(x[db].get("restart") for x in saved if db in x)] == [
        "p",
        "q",
    ]
    final = real_load()["pipeline"]  # a fresh read of the workspace state file
    for db in ("p", "q"):
        e = final[db]
        assert e["restart"] is None, db  # no pending mark is left behind
        assert e["index"] == 0  # restart-self is current again
        if case == "stop-before-exec":
            assert e["state"] == "running" and e.get("hold") is None, db
        else:
            assert e["state"] == "held", db
            assert e["hold"]["step"] == "restart-self"
            assert e["hold"]["reason"] == "restart failed: OSError"
