"""Resource estimates and journal caching (REQ-266)."""

from __future__ import annotations

import contextlib
import json
import os
import threading
from dataclasses import replace

import pytest

from beads_orch.app import pool
from beads_orch.core.admission import rule_work
from beads_orch.platform import estimates, journal
from beads_orch.platform import estimates as platform_estimates
from beads_orch.platform.estimates import COMMAND_DEFAULT_CORES, COMMAND_DEFAULT_MB


def _gate(**overrides):
    return {
        "type": "gate",
        "repo": "app",
        "stage": "merge",
        "peak_rss_mb": 1000,
        "cpu_s": 4,
        "duration_s": 2,
        **overrides,
    }


def _write(tmp_path, lines):
    path = tmp_path / "runs.jsonl"
    path.write_text(
        "".join(json.dumps({"v": 1, **line}) + "\n" for line in lines), encoding="utf-8"
    )
    return path


@pytest.mark.parametrize("agent", [False, True], ids=["gate", "agent"])
def test_req266_estimate_from_history(tmp_path, agent):
    key = {"type": "agent", "kind": "implement", "tool": "codex"} if agent else {}
    lines = [
        _gate(peak_rss_mb=1000, cpu_s=2, duration_s=2, **key),
        _gate(peak_rss_mb=1200, cpu_s=8, duration_s=4, **key),
        _gate(peak_rss_mb=1400, cpu_s=24, duration_s=8, **key),
    ]
    path = _write(tmp_path, lines)
    work, tool = ("implement", "codex") if agent else ("merge", "")
    assert platform_estimates.estimate(journal.read(path), work, "app", tool) == (1500, 2.5, "")


def test_req266_window_of_ten(tmp_path):
    lines = [_gate(peak_rss_mb=n * 100, cpu_s=n * 2) for n in range(1, 13)]
    path = _write(tmp_path, lines)
    assert platform_estimates.estimate(journal.read(path), "merge", "app", "") == (937.5, 9.375, "")


def test_req266_other_keys_ignored(tmp_path):
    valid = _gate(type="agent", kind="implement", tool="codex")
    bad = {**valid, "peak_rss_mb": 9000, "cpu_s": 100}
    invalid = [
        {**bad, "repo": "other"},
        {**bad, "tool": "claude"},
        {**bad, "kind": "review"},
        _gate(stage="attempt", peak_rss_mb=9000, cpu_s=100),
        _gate(stage="implement", peak_rss_mb=9000, cpu_s=100),
        {**bad, "type": "pipeline"},
        {k: v for k, v in valid.items() if k not in ("peak_rss_mb", "cpu_s")},
    ]
    for field in ("peak_rss_mb", "cpu_s", "duration_s"):
        invalid.extend({**bad, field: value} for value in (None, True, "1000"))
    invalid.append({**bad, "duration_s": 0})
    path = _write(tmp_path, [valid, _gate(), *invalid])
    lines = journal.read(path)
    assert platform_estimates.estimate(lines, "implement", "app", "codex") == (1250, 2.5, "")
    assert platform_estimates.estimate(lines, "merge", "app", "") == (1250, 2.5, "")
    # no own or same-work line: only the agent type of this repo is used, as a fallback
    assert platform_estimates.estimate(lines, "merge", "app", "codex")[2] == "type"


@pytest.mark.parametrize(
    ("with_history", "want"), [(True, (250.0, 0.625)), (False, (256.0, 0.5))], ids=["own", "none"]
)
def test_command_step_never_uses_the_gate_estimate(
    tmp_path, monkeypatch, harness, with_history, want
):
    """A command step (stage pipeline) has its own estimate, else a small fixed need; gates
    busy on a loaded host do not hold it (beads-orch-mt45p)."""
    gates = [_gate(stage="merge", peak_rss_mb=3000, cpu_s=25, duration_s=10)]
    own = [_gate(stage="pipeline", peak_rss_mb=200, cpu_s=4, duration_s=8)]
    lines = journal.read(_write(tmp_path, gates))
    assert platform_estimates.estimate(lines, "pipeline", "app", "") == (None, None, "")
    lines = journal.read(_write(tmp_path, gates + own))
    assert platform_estimates.estimate(lines, "pipeline", "app", "") == (250, 0.625, "")

    monkeypatch.setattr(pool, "_admission", object())
    history = _write(tmp_path, gates + (own if with_history else []))
    monkeypatch.setattr(journal, "path", lambda: history)
    monkeypatch.setattr(pool, "_estimates", platform_estimates.Estimates(history))
    need = pool.pool_need("pipeline", "app", "", gate=True)
    assert (need.mem_mb, need.cores) == want
    gate_need = pool.pool_need("merge", "app", "", gate=True)
    assert gate_need.cores == 3.125

    h = harness(cpu_target=90, max_gates=3)
    h.reading = pool.Readings(1800, 0, 7.5, 10)
    with h.adm.admit(_need(cores=3.0), "A: merge gate"):
        entered, _ = h.start(need, "app: command:install gate")
        assert entered.wait(5), h.logs
        assert h.logs == []
        waits, _ = h.start(_need(cores=gate_need.cores), "B: gate with the gate estimate")
        h.waiting()
        assert not waits.is_set()


def test_rule_work_key_is_bounded_and_covers_names_and_command():
    long = tuple(f"documentation-rule-number-{n}-" + "x" * 40 for n in range(8))
    key = rule_work("merge", long, "mkdocs build")
    assert len(key) < 40 and key.startswith("merge:rule:")
    assert key != rule_work("merge", long[:-1], "mkdocs build")  # every name counts
    assert key != rule_work("merge", long, "pytest")  # the whole command counts
    assert rule_work("merge", (), "pytest") == "merge"


@pytest.mark.parametrize(
    ("history", "light", "cores"),
    [
        ("own", True, 0.3125),  # small own history: light, no slot
        ("heavy", False, 6.25),  # a rule that runs a test suite keeps its slot and its estimate
        ("none", False, 6.25),  # no history: the full gate's need, a slot
        ("docs-only", False, None),  # only rule history: a full gate borrows nothing from it
    ],
)
def test_rule_gate_admission_uses_its_own_estimate(tmp_path, monkeypatch, history, light, cores):
    """A gate keyed `merge:rule:<digest>` is admitted on its own history; without a small one it
    is conservative; a full gate never inherits a rule gate's estimate (beads-orch-sm5bo)."""
    work = rule_work("merge", ("docs", "web"), "mkdocs build")
    full = _gate(stage="merge", peak_rss_mb=3000, cpu_s=40, duration_s=8)
    small = _gate(stage="merge", rules=["docs"], admission=work, peak_rss_mb=100, cpu_s=2)
    big = _gate(stage="merge", rules=["docs"], admission=work, peak_rss_mb=3000, cpu_s=40)
    other_cmd = rule_work("merge", ("docs", "web"), "pytest")
    stale = _gate(stage="merge", rules=["docs"], admission=other_cmd, peak_rss_mb=1, cpu_s=1)
    for line in (small, big, stale):
        line["duration_s"] = 8
    lines = {
        "own": [full, stale, small],
        "heavy": [full, stale, big],
        "none": [full, stale],
        "docs-only": [stale],  # another command's rule history only
    }[history]
    path = _write(tmp_path, lines)
    monkeypatch.setattr(pool, "_admission", object())
    monkeypatch.setattr(journal, "path", lambda: path)
    monkeypatch.setattr(pool, "_estimates", platform_estimates.Estimates(path))
    need = pool.pool_need(work, "app", "", gate=True)
    assert need.light is light
    if history == "docs-only":  # nothing to borrow: no estimate at all, a slot
        assert need.cores is None
        assert pool.pool_need("merge", "app", "", gate=True).cores is None
    else:
        assert round(need.cores, 4) == cores
        assert pool.pool_need("merge", "app", "", gate=True).cores == 6.25


def _rule_need(tmp_path, monkeypatch, lines, *, declared):
    work = rule_work("merge", ("docs",), "mkdocs build")
    path = _write(tmp_path, lines)
    monkeypatch.setattr(pool, "_admission", object())
    monkeypatch.setattr(journal, "path", lambda: path)
    monkeypatch.setattr(pool, "_estimates", platform_estimates.Estimates(path))
    return work, pool.pool_need(work, "app", "", gate=True, declared_light=declared)


def test_rule_gate_admission_estimate_declared_light_without_history(
    tmp_path, monkeypatch, harness
):
    full = _gate(stage="merge", peak_rss_mb=3000, cpu_s=40, duration_s=8)
    _, need = _rule_need(tmp_path, monkeypatch, [full], declared=True)
    assert (need.mem_mb, need.cores, need.light, need.source) == (
        COMMAND_DEFAULT_MB,
        COMMAND_DEFAULT_CORES,
        True,
        "declared-light",
    )
    assert (COMMAND_DEFAULT_MB, COMMAND_DEFAULT_CORES) == (256, 0.5)
    h = harness(cpu_target=90, gate_cpu_target=80, max_gates=2)
    h.reading = pool.Readings(1800, 0, 0, 10)
    with (
        h.adm.admit(_need(cores=3.0), "A: merge gate"),
        h.adm.admit(_need(cores=3.0), "B: merge gate"),
    ):
        entered, _ = h.start(need, "C: docs gate")
        assert entered.wait(5), h.logs


def test_rule_gate_admission_estimate_undeclared_without_history_is_full(tmp_path, monkeypatch):
    full = _gate(stage="merge", peak_rss_mb=3000, cpu_s=40, duration_s=8)
    _, need = _rule_need(tmp_path, monkeypatch, [full], declared=False)
    assert need.light is False
    assert need.cores == 6.25
    assert need.source == "full-gate fallback"


@pytest.mark.parametrize(
    ("peak", "cpu", "declared", "light", "source"),
    [
        (3000, 40, True, False, "history"),  # heavy history: a slot although declared
        (100, 2, False, True, "history"),  # light history: no slot although undeclared
    ],
)
def test_rule_gate_admission_own_history_beats_declaration(
    tmp_path, monkeypatch, peak, cpu, declared, light, source
):
    work = rule_work("merge", ("docs",), "mkdocs build")
    own = _gate(stage="merge", rules=["docs"], admission=work, peak_rss_mb=peak, cpu_s=cpu)
    own["duration_s"] = 8
    _, need = _rule_need(tmp_path, monkeypatch, [own], declared=declared)
    assert need.light is light
    assert need.source == source
    assert round(need.cores, 4) == round(cpu / 8 * 1.25, 4)


@pytest.mark.parametrize(
    ("names", "flags", "declared"),
    [
        (("a", "b"), (True, True), True),
        (("a", "b"), (True, None), False),
        (("a",), (False,), False),
        ((), (), False),
    ],
)
def test_rule_gate_admission_light_passed_only_when_all_rules_declare_it(
    monkeypatch, names, flags, declared
):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from beads_orch.adapters import gate as gate_adapter
    from beads_orch.app import gate as gates

    rules = [
        {"name": n, **({} if f is None else {"light": f})}
        for n, f in zip(names, flags, strict=True)
    ]
    monkeypatch.setattr(gates.C, "repos", {"db": {"gate_rules": rules}}, raising=False)
    plan = SimpleNamespace(
        scope="full", selected="x", check="", cmd="x", stage="merge", paths=(),
        by_rules=bool(names), names=names, note="",
    )  # fmt: skip
    monkeypatch.setattr(gates, "gate_plan", lambda *a, **k: plan)
    monkeypatch.setattr(gates, "log", lambda *a, **k: None)
    monkeypatch.setattr(gate_adapter, "gate_tree", lambda path: "T")
    monkeypatch.setattr(gate_adapter, "head", lambda path, rev="HEAD": "H")
    monkeypatch.setattr(gate_adapter, "gate_files", lambda *a, **k: SimpleNamespace(report=None))
    monkeypatch.setattr(gate_adapter, "remove_gate_files", lambda files: None)
    monkeypatch.setattr(gate_adapter, "stage_backends", lambda db, stage: ["shell"])
    seen = []

    def execute(db, cmd, path, report, **k):
        seen.append(k.get("light"))
        now = datetime.now(UTC)
        report(gate_adapter.GateRun(False, cmd, now, now, 0.0, "passed", False))
        return [True, "", "code", None]

    monkeypatch.setattr(gate_adapter, "execute", execute)
    monkeypatch.setattr(gates, "journal_gate", lambda **f: True)
    gates.run_gate("db", {"id": "t"}, "/tmp/wt", merge=True, scope="full")
    assert seen == [declared]


def test_light_gate_passes_while_full_gates_hold_the_slots(harness):
    h = harness(cpu_target=90, gate_cpu_target=80, max_gates=2)
    h.reading = pool.Readings(1800, 0, 0, 10)
    light = replace(_need(cores=0.3), light=True)
    with (
        h.adm.admit(_need(cores=3.0), "A: merge gate"),
        h.adm.admit(_need(cores=3.0), "B: merge gate"),
    ):
        entered, _ = h.start(light, "C: docs gate")
        assert entered.wait(5), h.logs
        waits, _ = h.start(_need(cores=3.0), "D: full gate")
        h.waiting()
        assert not waits.is_set()


def test_req266_no_history(tmp_path):
    path = _write(
        tmp_path, [{"type": "agent", "repo": "app", "kind": "implement", "tool": "codex"}]
    )
    assert platform_estimates.estimate(journal.read(path), "implement", "app", "codex") == (
        None,
        None,
        "",
    )


def test_req266_gate_estimate_prefers_active_profile(tmp_path):
    active = [
        _gate(gate_workers=4, nice=10, peak_rss_mb=1000, cpu_s=4, duration_s=2),
        _gate(gate_workers=4, nice=10, peak_rss_mb=1200, cpu_s=4, duration_s=2),
        _gate(gate_workers=4, nice=10, cpu_s=True),
        _gate(gate_workers=4, nice=10, cpu_s="4"),
    ]
    other = [
        _gate(peak_rss_mb=1000, cpu_s=12, duration_s=2),
        _gate(peak_rss_mb=1200, cpu_s=12, duration_s=2),
    ]
    lines = journal.read(_write(tmp_path, other + active))
    assert platform_estimates.estimate(lines, "merge", "app", "", (None, 4, 10)) == (1375, 2.5, "")
    assert platform_estimates.estimate(
        lines, "merge", "app", "", (None, 2, 5)
    ) == platform_estimates.estimate(lines, "merge", "app", "")


def test_req266_agent_estimate_ignores_profile(tmp_path):
    valid = {
        "type": "agent",
        "repo": "app",
        "kind": "implement",
        "tool": "codex",
        "peak_rss_mb": 1000,
        "cpu_s": 4,
        "duration_s": 2,
    }
    lines = journal.read(_write(tmp_path, [valid]))
    expected = platform_estimates.estimate(lines, "implement", "app", "codex")
    assert expected == (1250, 2.5, "")
    assert platform_estimates.estimate(lines, "implement", "app", "codex", (4, 10)) == expected


def test_req266_gate_estimate_skips_invalid_cpu_samples(tmp_path):
    active = _gate(gate_workers=4, nice=10, cpu_s=4, duration_s=2)
    invalid = [
        _gate(gate_workers=4, nice=10, cpu_s=True),
        _gate(gate_workers=4, nice=10, cpu_s="4"),
    ]
    lines = journal.read(_write(tmp_path, [active, *invalid]))
    assert platform_estimates.estimate(lines, "merge", "app", "", (None, 4, 10)) == (1250, 2.5, "")


@pytest.mark.parametrize("change", ["size", "mtime"])
def test_req266_cache_reads_once(tmp_path, monkeypatch, change):
    path = _write(tmp_path, [_gate()])
    read = journal.read
    reads = []

    def counted_read(path):
        reads.append(path)
        return read(path)

    monkeypatch.setattr(journal, "read", counted_read)
    cache = estimates.Estimates(path)
    assert cache.estimate("merge", "app", "") == (1250, 2.5, "")
    assert cache.estimate("implement", "app", "codex") == (None, None, "")
    assert cache.lines() == read(path)
    assert reads == [path]

    before = path.stat()
    if change == "size":
        _write(tmp_path, [_gate(), _gate(peak_rss_mb=1400)])
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        expected = (1500, 2.5, "")
    else:
        _write(tmp_path, [_gate(peak_rss_mb=1400)])
        assert path.stat().st_size == before.st_size
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
        expected = (1750, 2.5, "")
    assert cache.estimate("merge", "app", "") == expected
    assert cache.estimate("merge", "app", "") == expected
    assert cache.lines() == read(path)
    assert reads == [path, path]


# Admission tests synchronize on the condition and events, never elapsed time.
class _Harness:
    def __init__(self, monkeypatch, tmp_path, **limits):
        import threading

        from beads_orch.platform import schedule

        self.threading = threading
        self.limits = schedule.Active(max_parallel=2, **limits)
        self.reading = pool.Readings(1800, 0, 0, 12)
        self.samples = {}
        self.calls = 0
        self.now = 0
        self.logs = []
        self.threads = []
        self.errors = []
        self.path = tmp_path / "pool.json"
        self.adm = pool.Admission(
            readings=self.read,
            limits=lambda: self.limits,
            clock=lambda: self.now,
            waiting_path=self.path,
            rss=lambda tid: self.samples.get(tid),
        )
        monkeypatch.setattr(pool.util, "log", self.logs.append)

    def read(self):
        self.calls += 1
        self.adm.condition.notify_all()
        return self.reading

    def start(self, need, label="B: attempt gate", **kw):
        entered, release = self.threading.Event(), self.threading.Event()

        def run():
            try:
                with self.adm.admit(need, label, **kw):
                    entered.set()
                    release.wait()
            except Exception as e:  # noqa: BLE001 - report worker failures to the test
                self.errors.append(e)

        t = self.threading.Thread(target=run)
        self.threads.append((t, release))
        t.start()
        return entered, release

    def waiting(self, count=1):
        with self.adm.condition:
            assert self.adm.condition.wait_for(
                lambda: len(pool.read_waiting(self.path)) == count, timeout=5
            )

    def waiting_reasons(self, expected):
        # the rows are rewritten by each waiter's own recheck: wait for the final reasons
        with self.adm.condition:
            assert self.adm.condition.wait_for(
                lambda: {r["label"]: r["reason"] for r in pool.read_waiting(self.path)} == expected,
                timeout=5,
            )

    def recheck(self, **reading):
        from dataclasses import replace

        with self.adm.condition:
            self.reading = replace(self.reading, **reading)
            self.now += pool.SAMPLE_INTERVAL_S
            before = self.calls
            self.adm.condition.notify_all()
            assert self.adm.condition.wait_for(lambda: self.calls > before, timeout=5)

    def close(self):
        # Unblock every waiter even when an assertion failed.
        from beads_orch.platform import schedule

        with self.adm.condition:
            self.limits = schedule.Active(max_parallel=2, max_gates=100)
            for start in self.adm._waiting:
                start.tool_limit = None
            self.adm.condition.notify_all()
        for _, release in self.threads:
            release.set()
        for t, _ in self.threads:
            t.join(timeout=5)
            assert not t.is_alive()
        assert not self.errors


@pytest.fixture
def harness(monkeypatch, tmp_path):
    made = []

    def create(**limits):
        h = _Harness(monkeypatch, tmp_path, **limits)
        made.append(h)
        return h

    yield create
    for h in made:
        h.close()


def _need(mem=1500, cores=3, gate=True, tool="", work=None, repo="app"):
    work = work or ("attempt" if gate else "implement")
    return pool.Need(work, repo, tool, gate, mem, cores)


def test_req267_memory_would_not_fit(harness):
    h = harness(memory_reserve_mb=512)
    with h.adm.admit(_need(mem=1000, gate=False), "A: agent run"):
        entered, _ = h.start(_need())
        h.waiting()
        assert not entered.is_set()
        assert "free 800 MB" in h.logs[0]  # full running estimate reserved without RSS
        h.samples[h.threading.get_ident()] = 1000
        h.recheck(mem_available_mb=2200)
        assert entered.wait(5)


@pytest.mark.parametrize("unknown", [False, True])
@pytest.mark.parametrize("gate_cpu_target", [None, 10])
def test_req267_nothing_else_runs(harness, unknown, gate_cpu_target):
    h = harness(memory_reserve_mb=512, cpu_target=90, gate_cpu_target=gate_cpu_target)
    h.reading = pool.Readings(0, 1000, 100, 1)
    with h.adm.admit(_need(mem=None if unknown else 9000), "A: merge gate"):
        assert len(h.adm._running) == 1
    assert h.adm._running == []
    assert h.logs == []


def test_req267_unknown_need_waits(harness):
    h = harness(memory_reserve_mb=512)
    with h.adm.admit(_need(mem=0, gate=False), "A: agent run"):
        entered, _ = h.start(_need(mem=None, cores=None))
        h.waiting()
        assert not entered.is_set()
        assert h.logs == ["B: attempt gate waits: no estimate yet, waits until nothing else runs"]
    assert entered.wait(5)


def test_req267_platform_without_readings(harness):
    h = harness(memory_reserve_mb=512, cpu_target=90)
    h.reading = pool.Readings(None, None, None, 1)
    with h.adm.admit(_need(gate=False), "A: agent run"):
        with h.adm.admit(_need(), "B: attempt gate"):
            assert len(h.adm._running) == 2
    assert h.logs == []


@pytest.mark.parametrize("load, running", [(10.5, 1), (0, 10.5)])
def test_req267_cpu_check(harness, load, running):
    h = harness(cpu_target=90, max_gates=3)
    h.reading = pool.Readings(None, None, load, 12)
    with h.adm.admit(_need(cores=running, gate=False), "A: agent run"):
        entered, _ = h.start(_need())
        h.waiting()
        assert not entered.is_set()
        assert h.logs == [
            "B: attempt gate waits: cpu: busy 10.5 of 12 cores, need 3.0, target 90 %"
        ]
    assert entered.wait(5)


def test_req355_gate_share(harness):
    h = harness(cpu_target=90, gate_cpu_target=60, max_gates=2)
    h.reading = pool.Readings(None, None, 3.5, 6)
    with h.adm.admit(_need(cores=3.0), "A: merge gate"):
        gate_entered, _ = h.start(_need(cores=1), "B: attempt gate")
        h.waiting()
        assert not gate_entered.is_set()
        assert h.logs == [
            "B: attempt gate waits: cpu: gates 3.0 of 3.6 cores, need 1.0, gate share 60 %"
        ]
        agent_entered, _ = h.start(_need(cores=0.4, gate=False), "C: agent run")
        assert agent_entered.wait(5)
        assert not gate_entered.is_set()


def test_req355_agents_and_outside_load_do_not_count(harness):
    h = harness(cpu_target=90, gate_cpu_target=70, max_gates=2)
    h.reading = pool.Readings(None, None, 2.2, 6)
    with h.adm.admit(_need(cores=2.1), "A: merge gate"):
        with h.adm.admit(_need(cores=0.3, gate=False), "B: agent run"):
            with h.adm.admit(_need(cores=0.3, gate=False), "C: agent run"):
                gate_entered, _ = h.start(_need(cores=2.0), "D: attempt gate")
                assert gate_entered.wait(5)
                assert h.logs == []


def test_req355_machine_target_still_applies(harness):
    h = harness(cpu_target=90, gate_cpu_target=60, max_gates=2)
    h.reading = pool.Readings(None, None, 4.8, 6)
    with h.adm.admit(_need(cores=0.3, gate=False), "A: agent run"):
        gate_entered, _ = h.start(_need(cores=1), "B: attempt gate")
        h.waiting()
        assert not gate_entered.is_set()
        assert h.logs == ["B: attempt gate waits: cpu: busy 4.8 of 6 cores, need 1.0, target 90 %"]


def test_req355_unset_keeps_cpu_target(harness):
    h = harness(cpu_target=90, max_gates=2)
    h.reading = pool.Readings(None, None, 3.5, 6)
    with h.adm.admit(_need(cores=3.5), "A: merge gate"):
        entered, _ = h.start(_need(cores=1), "B: attempt gate")
        assert entered.wait(5), h.logs
        assert h.logs == []


def test_req355_only_gates(harness):
    h = harness(gate_cpu_target=60, max_gates=2)
    h.reading = pool.Readings(None, None, 3.5, 6)
    with h.adm.admit(_need(cores=3.5), "A: merge gate"):
        agent_entered, _ = h.start(_need(mem=None, cores=None, gate=False), "B: agent run")
        assert agent_entered.wait(5)
        gate_entered, _ = h.start(_need(mem=None, cores=None), "C: attempt gate")
        h.waiting()
        assert not gate_entered.is_set()
        assert h.logs == ["C: attempt gate waits: no estimate yet, waits until nothing else runs"]


def test_req355_agent_never_reads_gate_key(harness):
    h = harness(cpu_target=90, gate_cpu_target=10)
    h.reading = pool.Readings(None, None, 1, 12)
    with h.adm.admit(_need(cores=1), "A: merge gate"):
        entered, _ = h.start(_need(cores=1, gate=False), "B: agent run")
        assert entered.wait(5), h.logs
        assert h.logs == []
        h.reading = pool.Readings(None, None, 12, 12)
        refused, _ = h.start(_need(cores=1, gate=False), "C: agent run")
        h.waiting()
        assert not refused.is_set()
        assert h.logs == ["C: agent run waits: cpu: busy 12.0 of 12 cores, need 1.0, target 90 %"]


def test_req355_only_gate_key_without_load_average(harness):
    h = harness(gate_cpu_target=60)
    h.reading = pool.Readings(None, None, None, 12)
    with h.adm.admit(_need(cores=3, gate=False), "A: agent run"):
        entered, _ = h.start(_need(cores=3), "B: attempt gate")
        assert entered.wait(5), h.logs
        assert h.logs == []


def test_req355_memory_check_comes_before_gate_target(harness):
    h = harness(memory_reserve_mb=512, gate_cpu_target=60)
    h.reading = pool.Readings(1800, 0, 12, 12)  # load alone would refuse the gate too
    with h.adm.admit(_need(mem=1000, cores=1, gate=False), "A: agent run"):
        entered, _ = h.start(_need(cores=1), "B: attempt gate")
        h.waiting()
        assert not entered.is_set()
        assert h.logs == [
            "B: attempt gate waits: memory: need 1500 MB, free 800 MB above reserve 512 MB"
        ]


def test_req267_swap_growth(harness):
    h = harness(memory_reserve_mb=512)
    with h.adm.admit(_need(mem=0, gate=False), "A: agent run"):
        h.reading = pool.Readings(10000, 65, 0, 12)
        entered, _ = h.start(_need())
        h.waiting()
        assert not entered.is_set()
        assert h.logs == ["B: attempt gate waits: swap use growing"]
        h.recheck(swap_used_mb=129)  # growth of exactly 64 MB is allowed
        assert entered.wait(5)


def test_req265_second_gate_waits(harness):
    h = harness(max_gates=1)
    with h.adm.admit(_need(), "A: merge gate"):
        entered, _ = h.start(_need())
        h.waiting()
        assert not entered.is_set()
        assert h.logs == ["B: attempt gate waits: max_gates 1 reached"]
    assert entered.wait(5)


def test_req265_tool_limit(harness):
    h = harness()
    need = _need(gate=False, tool="claude-opus")
    with h.adm.admit(need, "A: agent run", tool_limit=1):
        entered, _ = h.start(need, "B: agent run", tool_limit=1)
        h.waiting()
        assert not entered.is_set()
        assert h.logs == ["B: agent run waits: tool claude-opus at max_parallel 1"]
    assert entered.wait(5)


def test_req268_gate_waits_for_memory(harness):
    h = harness(memory_reserve_mb=512, cpu_target=90)
    with h.adm.admit(_need(mem=0, gate=False), "A: agent run"):
        entered, _ = h.start(_need())
        h.waiting()
        before = h.path.stat().st_mtime_ns
        for _ in range(3):
            h.recheck()
        assert h.logs == [
            "B: attempt gate waits: memory: need 1500 MB, free 1800 MB above reserve 512 MB"
        ]
        assert not entered.is_set()
        assert h.path.stat().st_mtime_ns == before
        assert pool.read_waiting(h.path) == [
            dict(
                label="B: attempt gate",
                work="attempt",
                reason=h.logs[0].split(" waits: ")[1],
                mem_mb=1500,
                cores=3,
            )
        ]
        h.recheck(mem_available_mb=10000, load1=11)
        assert len(h.logs) == 2 and "cpu:" in h.logs[1]
        h.recheck(load1=0)
        assert entered.wait(5)
        with h.adm.condition:
            assert pool.read_waiting(h.path) == []


def test_req268_fifo(harness):
    h = harness(max_gates=1)
    with h.adm.admit(_need(), "A: merge gate"):
        first, release = h.start(_need(), "B: attempt gate")
        h.waiting()
        second, _ = h.start(_need(), "C: merge gate")
        h.waiting(2)
    assert first.wait(5)
    assert not second.is_set()
    release.set()
    assert second.wait(5)


def _release(**kw):
    return _need(work="release", **kw)


def test_req673_release_passes_earlier_merge_gate(harness):
    h = harness(max_gates=1)
    with h.adm.admit(_need(), "A: attempt gate"):
        merge, merge_release = h.start(_need(work="merge"), "app-7: merge gate")
        h.waiting()
        rel, rel_release = h.start(_release(), "app: release gate")
        h.waiting(2)
        assert [r["label"] for r in pool.read_waiting(h.path)] == [
            "app: release gate",
            "app-7: merge gate",
        ]
    assert rel.wait(5)
    assert not merge.is_set()
    assert "app-7: merge gate waits: waiting for release gate" in h.logs
    rel_release.set()
    assert merge.wait(5)


def test_expedited_gate_is_admitted_before_earlier_waiting_gates(harness):
    h = harness(max_gates=1)
    with h.adm.admit(_need(), "A: attempt gate"):
        first, _ = h.start(_need(), "app-1: attempt gate")
        h.waiting()
        second, _ = h.start(_need(), "app-2: attempt gate")
        h.waiting(2)
        fast, fast_release = h.start(
            pool.Need("attempt", "app", "", True, 1500, 3, expedited=True), "app-3: attempt gate"
        )
        h.waiting(3)
        assert [r["label"] for r in pool.read_waiting(h.path)][0] == "app-3: attempt gate"
    assert fast.wait(5)
    assert not first.is_set() and not second.is_set()
    assert "gate of app-3 goes first (expedited)" in h.logs
    fast_release.set()
    assert first.wait(5)
    assert pool.pool_need("attempt", "app", "", gate=True, expedited=True).expedited is True


def test_req673_two_release_gates(harness):
    h = harness(max_gates=1)
    with h.adm.admit(_need(), "A: attempt gate"):
        a, a_release = h.start(_release(repo="a"), "a: release gate")
        h.waiting()
        b, _ = h.start(_release(repo="b"), "b: release gate")
        h.waiting(2)
    assert a.wait(5)
    assert not b.is_set()
    a_release.set()
    assert b.wait(5)


def test_req674_gate_share_holds_attempt_gate(harness):
    h = harness(gate_cpu_target=60)
    h.reading = pool.Readings(1800, 0, 0, 6)
    with h.adm.admit(_need(cores=4.0), "A: merge gate"):
        rel, _ = h.start(_release(cores=4.4), "app: release gate")
        h.waiting()
        entered, _ = h.start(_need(cores=1.0), "B: attempt gate")
        h.waiting(2)
        for _ in range(3):
            h.recheck()
        assert h.logs.count("B: attempt gate waits: waiting for release gate") == 1
        assert not entered.is_set() and not rel.is_set()
    assert rel.wait(5)
    assert not entered.is_set()


def test_req674_agents_not_held(harness):
    h = harness(max_gates=2)
    with h.adm.admit(_need(), "A: merge gate"), h.adm.admit(_need(), "B: merge gate"):
        rel, _ = h.start(_release(), "app: release gate")
        h.waiting()
        assert h.logs == ["app: release gate waits: max_gates 2 reached"]
        agent, _ = h.start(_need(gate=False, work="review"), "C: review agent run")
        assert agent.wait(5)
        assert not rel.is_set()


def test_req674_memory_wait_does_not_hold(harness):
    h = harness(memory_reserve_mb=512, cpu_target=90)
    with h.adm.admit(_need(mem=0, gate=False), "A: agent run"):
        rel, _ = h.start(_release(mem=3000), "app: release gate")
        h.waiting()
        assert "memory:" in h.logs[0]
        merge, _ = h.start(_need(mem=500, cores=1, work="merge"), "C: merge gate")
        assert merge.wait(5)
        assert not rel.is_set()
        assert not any("waiting for release gate" in line for line in h.logs)


def test_req674_running_gates_finish(harness):
    h = harness(max_gates=2)
    first_in, first_out = h.start(_need(work="merge"), "A: merge gate")
    second_in, second_out = h.start(_need(work="merge"), "B: merge gate")
    assert first_in.wait(5) and second_in.wait(5)
    rel, _ = h.start(_release(), "app: release gate")
    h.waiting()
    assert not rel.is_set()
    assert first_in.is_set() and second_in.is_set()
    first_out.set()
    assert rel.wait(5)
    assert h.adm._running and not h.errors


HOLD = "waiting for release gate"


def _two_running_gates(h):
    """Fill max_gates = 2 with two running gates; returns their release events."""
    a_in, a_out = h.start(_need(work="merge"), "A: merge gate")
    b_in, b_out = h.start(_need(work="merge"), "B: merge gate")
    assert a_in.wait(5) and b_in.wait(5)
    return a_out, b_out


def test_req268_gate_held_for_release_logs_once(harness):
    h = harness(max_gates=2)
    _two_running_gates(h)
    rel, _ = h.start(_release(), "app: release gate")
    h.waiting()
    held, _ = h.start(_need(work="merge"), "C: merge gate")
    h.waiting(2)
    for _ in range(3):
        h.recheck()
    assert [line for line in h.logs if line.startswith("C:")] == [f"C: merge gate waits: {HOLD}"]
    assert not held.is_set() and not rel.is_set()


def test_req673_no_release_waits_keeps_fifo(harness):
    h = harness(max_gates=1)
    with h.adm.admit(_need(), "A: attempt gate"):
        first, first_release = h.start(_need(work="merge"), "B: merge gate")
        h.waiting()
        second, _ = h.start(_need(work="merge"), "C: merge gate")
        h.waiting(2)
        assert [r["label"] for r in pool.read_waiting(h.path)] == ["B: merge gate", "C: merge gate"]
    assert first.wait(5)
    assert not second.is_set()
    assert not any(HOLD in line for line in h.logs)
    first_release.set()
    assert second.wait(5)


@pytest.mark.parametrize("work", ["pipeline", "rerun", "merge", "attempt"])
def test_req674_every_gate_work_is_held(harness, work):
    h = harness(max_gates=2)
    _two_running_gates(h)
    rel, _ = h.start(_release(), "app: release gate")
    h.waiting()
    entered, _ = h.start(_need(work=work), f"X: {work} gate")
    h.waiting(2)
    assert not entered.is_set()
    rows = {r["label"]: r["reason"] for r in pool.read_waiting(h.path)}
    assert rows[f"X: {work} gate"] == HOLD
    assert rows["app: release gate"] == "max_gates 2 reached"


@pytest.mark.parametrize(
    ("limits", "reading", "need", "expected"),
    [
        ({"memory_reserve_mb": 512}, (10000, 65, 0, 12), {}, "swap use growing"),
        ({"cpu_target": 90}, (1800, 0, 12, 12), {}, "cpu: busy"),
        ({"memory_reserve_mb": 512}, (10000, 0, 0, 12), {"mem": None}, "no estimate yet"),
    ],
    ids=["swap", "cpu-busy", "no-estimate"],
)
def test_req674_other_reasons_hold_nothing(harness, limits, reading, need, expected):
    h = harness(**limits)
    with h.adm.admit(_need(mem=0, cores=0, gate=False), "A: agent run"):
        h.reading = pool.Readings(*reading)
        if expected == "swap use growing":  # growth shows at every check
            swap = [reading[1]]

            def growing():
                swap[0] += 100
                return pool.Readings(reading[0], swap[0], reading[2], reading[3])

            h.adm.readings = growing
        rel, _ = h.start(_release(**need), "app: release gate")
        h.waiting()
        assert expected in h.logs[0]
        merge, _ = h.start(_need(mem=0, cores=0, work="merge"), "C: merge gate")
        if expected != "no estimate yet":
            h.waiting(2)
        assert not rel.is_set()
        assert not any(HOLD in line for line in h.logs)
        if expected == "no estimate yet":
            assert merge.wait(5)  # its own checks pass


def test_req674_reasons_change_back_when_release_starts(harness):
    h = harness(max_gates=2)
    first_out, _ = _two_running_gates(h)
    rel, _ = h.start(_release(), "app: release gate")
    h.waiting()
    merge, _ = h.start(_need(work="merge"), "C: merge gate")
    attempt, _ = h.start(_need(), "D: attempt gate")
    h.waiting(3)
    before = list(h.logs)
    assert f"C: merge gate waits: {HOLD}" in before and f"D: attempt gate waits: {HOLD}" in before
    first_out.set()
    assert rel.wait(5)
    h.waiting_reasons(
        {"C: merge gate": "max_gates 2 reached", "D: attempt gate": "max_gates 2 reached"}
    )
    for label in ("C: merge gate", "D: attempt gate"):
        mine = [line for line in h.logs if line.startswith(label)]
        assert mine[-1] == f"{label} waits: max_gates 2 reached"  # the reason changed back
        assert sum(HOLD in line for line in mine) == 1
    rows = {r["label"]: r["reason"] for r in pool.read_waiting(h.path)}
    assert rows == {
        "C: merge gate": "max_gates 2 reached",
        "D: attempt gate": "max_gates 2 reached",
    }
    assert not merge.is_set() and not attempt.is_set()


def test_req674_second_release_gate_is_not_held_by_the_first(harness):
    h = harness(max_gates=2)
    _two_running_gates(h)
    a, _ = h.start(_release(repo="a"), "a: release gate")
    h.waiting()
    b, _ = h.start(_release(repo="b"), "b: release gate")
    h.waiting(2)
    rows = {r["label"]: r["reason"] for r in pool.read_waiting(h.path)}
    assert rows == {
        "a: release gate": "max_gates 2 reached",
        "b: release gate": "max_gates 2 reached",
    }
    assert not any(HOLD in line for line in h.logs)
    assert not a.is_set() and not b.is_set()


def test_req673_pool_json_order_is_admission_order(harness):
    h = harness(max_gates=1)
    with h.adm.admit(_need(), "A: attempt gate"):
        for count, (label, need) in enumerate(
            [
                ("B: merge gate", _need(work="merge")),
                ("a: release gate", _release(repo="a")),
                ("C: attempt gate", _need()),
                ("b: release gate", _release(repo="b")),
            ],
            start=1,
        ):
            h.start(need, label)
            h.waiting(count)
        assert [r["label"] for r in pool.read_waiting(h.path)] == [
            "a: release gate",
            "b: release gate",
            "B: merge gate",
            "C: attempt gate",
        ]


def test_req674_held_start_cancelled_by_stop_leaves_pool_json(harness):
    h = harness(max_gates=2)
    _two_running_gates(h)
    stopped, outcome = set(), []
    h.adm.stopping = lambda: h.threading.get_ident() in stopped

    def run_held():
        try:
            with h.adm.admit(_need(work="merge"), "C: merge gate"):
                outcome.append("started")
        except pool.StartCancelled:
            outcome.append("cancelled")

    rel, _ = h.start(_release(), "app: release gate")
    h.waiting()
    t = h.threading.Thread(target=run_held)
    t.start()
    h.waiting(2)
    assert [r["label"] for r in pool.read_waiting(h.path)] == [
        "app: release gate",
        "C: merge gate",
    ]
    with h.adm.condition:
        stopped.add(t.ident)
        h.adm.condition.notify_all()
    t.join(timeout=5)
    assert not t.is_alive()
    assert outcome == ["cancelled"]
    assert [r["label"] for r in pool.read_waiting(h.path)] == ["app: release gate"]
    assert not rel.is_set()


def test_req267_admission_off_by_default(harness):
    h = harness()
    pool.uninstall()
    with pool.admit(_need(mem=None), "A", tool_limit=0):
        assert h.adm._running == []
    pool.install(h.adm)
    try:
        with pool.admit(_need(), "B"):
            assert len(h.adm._running) == 1
    finally:
        pool.uninstall()


def test_req267_checks_disabled(harness):
    h = harness(max_gates=2)
    with h.adm.admit(_need(), "A"):
        with h.adm.admit(_need(mem=None, cores=None), "B"):
            assert len(h.adm._running) == 2


def test_req263_job_slots(harness):
    from beads_orch.platform import schedule

    h = harness()
    assert h.adm.slots_free(1)
    assert not h.adm.slots_free(2)
    h.limits = schedule.Active(max_parallel=1)
    assert not h.adm.slots_free(1)


@pytest.mark.parametrize("text", [None, "garbage", "{}", '[{}, 1, "bad"]', "["])
def test_req268_read_waiting(tmp_path, text):
    path = tmp_path / "pool.json"
    if text is not None:
        path.write_text(text)
    assert pool.read_waiting(path) == ([{}] if text == '[{}, 1, "bad"]' else [])


@pytest.mark.parametrize(
    "meminfo",
    [
        None,
        "bad",
        "MemAvailable: invalid kB\nSwapTotal: 2 kB",
        "MemAvailable: 1843200 kB\nSwapTotal: 2048 kB\nSwapFree: 1024 kB",
    ],
)
def test_req267_read_readings(tmp_path, monkeypatch, meminfo):
    if meminfo is not None:
        (tmp_path / "meminfo").write_text(meminfo)
    monkeypatch.setattr(os, "getloadavg", lambda: (2.5, 0, 0), raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 12)
    r = pool.read_readings(tmp_path)
    valid = meminfo is not None and "1843200" in meminfo
    assert r == pool.Readings(1800 if valid else None, 1 if valid else None, 2.5, 12)


@pytest.mark.parametrize("missing", [False, True])
def test_req267_load_unavailable(tmp_path, monkeypatch, missing):
    if missing:
        monkeypatch.delattr(os, "getloadavg", raising=False)
    else:

        def unavailable():
            raise OSError("unsupported")

        monkeypatch.setattr(os, "getloadavg", unavailable, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: None)
    assert pool.read_readings(tmp_path) == pool.Readings(None, None, None, 1)


def _hold_job(started, release):
    def fn(job):
        started.set()
        assert release.wait(60)
        return job.id

    return fn


def test_req263_start_refuses_owned_key_and_full_pool():
    import threading

    p = pool.Pool(max_parallel=lambda: 2)
    started, release = threading.Event(), threading.Event()
    a = p.start("ticket", {pool.ticket_key("d", "1")}, _hold_job(started, release), job_id="a")
    assert a is not None and started.wait(60)
    fn = _hold_job(threading.Event(), release)
    # an owned key is refused although a slot is free
    assert (
        p.start("merge", {pool.target_key("d", "main"), pool.ticket_key("d", "1")}, fn, job_id="x")
        is None
    )
    assert pool.target_key("d", "main") not in p.owned
    b = p.start("ticket", {pool.ticket_key("d", "2")}, fn, job_id="b")
    assert b is not None
    # no slot is free: a free key is refused
    assert p.free_slots() == 0
    assert p.start("ticket", {pool.ticket_key("d", "3")}, fn, job_id="c") is None
    release.set()
    got = []
    while len(got) < 2:
        got += p.wait(60)
    assert {j.id for j in got} == {"a", "b"}
    assert p.owned == set()


def test_req264_pipeline_key_blocks_same_repo_only():
    import threading

    p = pool.Pool(max_parallel=lambda: 3)
    release = threading.Event()
    started = threading.Event()
    assert p.start("pipeline", {pool.pipeline_key("a")}, _hold_job(started, release), job_id="1")
    assert started.wait(60)
    fn = _hold_job(threading.Event(), release)
    assert p.start("pipeline", {pool.pipeline_key("a")}, fn, job_id="2") is None
    assert p.start("pipeline", {pool.pipeline_key("b")}, fn, job_id="3") is not None
    release.set()
    got = []
    while len(got) < 2:
        got += p.wait(60)
    assert p.owned == set()


def test_req263_keys_are_freed_after_an_exception_in_fn():
    p = pool.Pool(max_parallel=lambda: 1)
    key = {pool.ticket_key("d", "1")}

    def boom(job):
        raise ValueError("boom")

    job = p.start("ticket", key, boom, job_id="1")
    assert job is not None
    (ended,) = p.wait(60)
    assert isinstance(ended.error, ValueError) and p.failed == [ended]
    assert not ended.thread.is_alive()
    assert p.owned == set() and p.free_slots() == 1
    again = p.start("ticket", key, lambda j: "ok", job_id="2")
    assert again is not None
    assert p.wait(60)[0].result == "ok"


def test_req264_merge_job_owns_its_tickets_and_target():
    import threading

    p = pool.Pool(max_parallel=lambda: 3)
    started, release = threading.Event(), threading.Event()
    keys = {pool.target_key("d", "main"), pool.ticket_key("d", "1")}
    assert p.start("merge", keys, _hold_job(started, release), job_id="m")
    assert started.wait(60)
    fn = _hold_job(threading.Event(), release)
    # the merged ticket is not offered as a ticket job, the target takes no second merge
    assert p.start("ticket", {pool.ticket_key("d", "1")}, fn, job_id="t") is None
    other = {pool.target_key("d", "main"), pool.ticket_key("d", "2")}
    assert p.start("merge", other, fn, job_id="m2") is None
    assert pool.ticket_key("d", "2") not in p.owned
    # another target with another ticket is free
    free = {pool.target_key("d", "dev"), pool.ticket_key("d", "3")}
    assert p.start("merge", free, fn, job_id="m3") is not None
    release.set()
    got = []
    while len(got) < 2:
        got += p.wait(60)
    assert p.owned == set()


def test_req272_waiting_start_is_cancelled_even_if_another_start_rewrites_its_reason(harness):
    h = harness()
    stop = []
    h.adm.stopping = lambda: bool(stop)
    need = _need(gate=False, tool="claude-opus")
    body, outcome = [], []

    def run_b():
        try:
            with h.adm.admit(need, "B: agent run", tool_limit=1):
                body.append("B")
        except pool.StartCancelled:
            outcome.append("cancelled")

    with h.adm.admit(need, "A: agent run", tool_limit=1):
        t = h.threading.Thread(target=run_b)
        t.start()
        h.waiting()
        with h.adm.condition:
            stop.append(True)
    # A released its slot; C (A's gate) recomputes the queue, possibly before B resumes
    with contextlib.suppress(pool.StartCancelled), h.adm.admit(_need(), "A: attempt gate"):
        pass
    t.join(timeout=5)
    assert not t.is_alive()
    assert outcome == ["cancelled"] and body == []


ESC = "\u001b[31m10"
FORGED = [True, "4", 10**30, ESC]
FIELDS = [(f, v) for f in ("gate_workers", "nice") for v in FORGED]
IDS = [f"{f}-{type(v).__name__}" for f, v in FIELDS]


def _run_line(**kw):
    line = {"type": "gate", "repo": "app", "stage": "merge", "duration_s": 10}
    return line | {"peak_rss_mb": 1000, "cpu_s": 10} | kw


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_admission_ignores_forged_lines(field, value):
    lines = [
        _run_line(gate_workers=4, nice=10, peak_rss_mb=800, cpu_s=10),
        _run_line(**{field: value}, peak_rss_mb=9000, cpu_s=90),
        _run_line(gate_workers=2, nice=10, peak_rss_mb=5000, cpu_s=50),
    ]
    assert platform_estimates.estimate(lines, "merge", "app", "", profile=(None, 4, 10)) == (
        1000.0,
        1.25,
        "",
    )


@pytest.mark.parametrize(("field", "value"), FIELDS, ids=IDS)
def test_req283_admission_falls_back_when_only_forged_lines_claim_the_profile(field, value):
    lines = [_run_line(**{field: value}, peak_rss_mb=800, cpu_s=10)]
    assert platform_estimates.estimate(lines, "merge", "app", "", profile=(None, 4, 10)) == (
        1000.0,
        1.25,
        "",
    )
    assert platform_estimates.estimate(lines, "merge", "app", "", profile=(None, None, 0)) == (
        1000.0,
        1.25,
        "",
    )


def _hold(p, keys, release):
    started = threading.Event()

    def fn(job):
        started.set()
        release.wait(10)

    job = p.start("t", keys, fn, job_id="j")
    assert job is not None
    assert started.wait(10)
    return job


def test_req292_claim_free_keys_owned_inside_only():
    p = pool.Pool(max_parallel=lambda: 2)
    with p.claim(["k"], wait=False, stopping=lambda: False) as got:
        assert got is True
        assert p.owned == {"k"}
    assert p.owned == set()


def test_req292_claim_busy_no_wait_yields_false():
    p = pool.Pool(max_parallel=lambda: 2)
    release = threading.Event()
    job = _hold(p, ["k"], release)
    try:
        with p.claim(["k", "x"], wait=False, stopping=lambda: False) as got:
            assert got is False
            assert p.owned == {"k"}
            assert not p._wanted
    finally:
        release.set()
        job.done.wait(10)


def test_req292_claim_waits_for_job_and_blocks_start():
    p = pool.Pool(max_parallel=lambda: 4)
    release = threading.Event()
    job = _hold(p, ["k"], release)
    waiting = threading.Event()
    calls: list[set[str]] = []
    results: list[bool] = []
    held = threading.Event()
    leave = threading.Event()

    def on_wait(busy):
        calls.append(busy)
        waiting.set()

    def run():
        with p.claim(["k", "x"], wait=True, stopping=lambda: False, on_wait=on_wait) as got:
            results.append(got)
            held.set()
            leave.wait(10)

    t = threading.Thread(target=run)
    t.start()
    assert waiting.wait(10)
    assert p.start("t", ["k"], lambda j: None, job_id="j2") is None
    assert p.start("t", ["x"], lambda j: None, job_id="j2x") is None
    release.set()
    assert held.wait(10)
    assert job.done.is_set()
    assert p.start("t", ["k"], lambda j: None, job_id="j3") is None
    assert p.start("t", ["x"], lambda j: None, job_id="j3x") is None
    leave.set()
    t.join(10)
    job.thread.join(10)
    assert not t.is_alive() and not job.thread.is_alive()
    assert results == [True]
    assert calls == [{"k"}]
    assert p.owned == set() and not p._wanted
    again = p.start("t", ["k", "x"], lambda j: None, job_id="after")
    assert again is not None
    assert again.done.wait(10)


def test_req292_claim_stopping_yields_false_and_frees():
    p = pool.Pool(max_parallel=lambda: 2)
    release = threading.Event()
    job = _hold(p, ["k"], release)
    stop = threading.Event()
    results: list[bool] = []

    def run():
        with p.claim(["k"], wait=True, stopping=stop.is_set, on_wait=lambda b: stop.set()) as got:
            results.append(got)

    t = threading.Thread(target=run)
    t.start()
    t.join(10)
    assert results == [False]
    assert not p._wanted and p.owned == {"k"}
    release.set()
    job.done.wait(10)


def test_req292_claim_stop_after_owner_ends_yields_false():
    p = pool.Pool(max_parallel=lambda: 2)
    release = threading.Event()
    job = _hold(p, ["k"], release)
    stop = threading.Event()
    results: list[bool] = []

    def on_wait(busy):
        release.set()
        assert job.done.wait(10)
        stop.set()

    def run():
        with p.claim(["k"], wait=True, stopping=stop.is_set, on_wait=on_wait) as got:
            results.append(got)

    t = threading.Thread(target=run)
    t.start()
    t.join(10)
    assert results == [False]
    assert not p._wanted and p.owned == set()


def test_req292_overlapping_claims_keep_wanted_until_last_ends():
    p = pool.Pool(max_parallel=lambda: 4)
    release = threading.Event()
    job = _hold(p, ["k"], release)
    stop = threading.Event()
    waiting = [threading.Event(), threading.Event()]
    stops = [stop.is_set, lambda: False]
    done: list[threading.Thread] = []

    def run(i):
        with p.claim(["k", "x"], wait=True, stopping=stops[i], on_wait=lambda b: waiting[i].set()):
            pass

    for i in range(2):
        t = threading.Thread(target=run, args=(i,))
        t.start()
        done.append(t)
        assert waiting[i].wait(10)
    stop.set()
    done[0].join(10)
    assert p.start("t", ["x"], lambda j: None, job_id="jx") is None
    release.set()
    job.done.wait(10)
    done[1].join(10)
    assert not p._wanted and p.owned == set()


def test_req292_claim_exception_frees_keys():
    p = pool.Pool(max_parallel=lambda: 2)
    with pytest.raises(RuntimeError), p.claim(["k"], wait=False, stopping=lambda: False):
        raise RuntimeError("boom")
    assert p.owned == set() and not p._wanted


def test_req292_module_claim_installed_and_not():
    with pool.claim(["k"], wait=False) as got:
        assert got is True
    p = pool.Pool(max_parallel=lambda: 2)
    pool.install_pool(p)
    try:
        with pool.claim(["k"], wait=False) as got:
            assert got is True
            assert p.owned == {"k"}
    finally:
        pool.uninstall_pool()
    assert p.owned == set()
    with pool.claim(["k"], wait=False):
        assert p.owned == set()


def test_req292_on_wait_runs_outside_the_pools_condition():
    p = pool.Pool(max_parallel=lambda: 4)
    release = threading.Event()
    job = _hold(p, ["A"], release)
    seen: list[tuple[set[str], int]] = []
    errors: list[BaseException] = []
    probed, callback_done = threading.Event(), threading.Event()

    def probe():
        seen.append((p.owned, p.free_slots()))
        probed.set()

    def on_wait(busy):
        other = threading.Thread(target=probe)
        other.start()
        try:
            # blocks until timeout if on_wait held the condition
            assert probed.wait(10), "probe blocked: on_wait runs inside the condition"
        finally:
            release.set()
            other.join(10)
        callback_done.set()

    def run():
        try:
            with p.claim(["A"], wait=True, stopping=lambda: False, on_wait=on_wait):
                pass
        except BaseException as exc:  # noqa: BLE001 - reported in the main thread
            errors.append(exc)

    t = threading.Thread(target=run)
    t.start()
    try:
        t.join(20)
        assert not t.is_alive()
        assert not errors, errors
        assert callback_done.is_set() and probed.is_set()
        assert seen and seen[0][0] == {"A"}
    finally:
        release.set()
        t.join(10)
        job.done.wait(10)


@pytest.mark.req("REQ-335")
def test_req335_estimate_host():
    on_a = _gate(host="a", cpus=6, peak_rss_mb=2000, cpu_s=4, duration_s=2)
    on_b = _gate(host="b", cpus=6, peak_rss_mb=1000, cpu_s=4, duration_s=2)
    assert platform_estimates.estimate([on_a, on_b], "merge", "app", "", ("b", 6, 0)) == (
        1250.0,
        2.5,
        "",
    )
    # no like line on host b: the last ten of any profile (ADR-0049 Decision 6)
    assert platform_estimates.estimate([on_a], "merge", "app", "", ("b", 6, 0)) == (2500.0, 2.5, "")
    assert platform_estimates.estimate([on_a], "merge", "app", "", ("a", 6, 0)) == (2500.0, 2.5, "")
    assert platform_estimates.estimate([on_a, on_b], "merge", "app", "", ("a", 8, 0)) == (
        1875.0,
        2.5,
        "",
    )


def _agent(kind="review", tool="codex", repo="app", mem=500, **overrides):
    return {
        "type": "agent",
        "repo": repo,
        "kind": kind,
        "tool": tool,
        "peak_rss_mb": mem,
        "cpu_s": 4,
        "duration_s": 2,
        **overrides,
    }


def test_req550_same_work_other_tool():
    lines = [_agent(mem=400), _agent(mem=600)]
    assert platform_estimates.estimate(lines, "review", "app", "claude") == (625.0, 2.5, "work")


def test_req550_same_type_other_work():
    lines = [_gate(stage="attempt", peak_rss_mb=800), _agent(kind="implement", mem=100)]
    assert platform_estimates.estimate(lines, "merge", "app", "") == (1000.0, 2.5, "type")
    # agent type: same work is empty, any agent run of the repo counts
    assert platform_estimates.estimate(lines, "review", "app", "claude") == (125.0, 2.5, "type")


def test_req550_own_key_wins():
    lines = [_agent(tool="claude", mem=200), _agent(tool="codex", mem=2000), _gate()]
    assert platform_estimates.estimate(lines, "review", "app", "claude") == (250.0, 2.5, "")


def test_req550_other_repos_do_not_count():
    lines = [_agent(repo="other"), _gate(repo="other")]
    assert platform_estimates.estimate(lines, "review", "app", "claude") == (None, None, "")
    assert platform_estimates.estimate(lines, "merge", "app", "") == (None, None, "")


def test_req550_no_history():
    lines = [{"type": "agent", "repo": "app", "kind": "review", "tool": "codex"}]
    assert platform_estimates.estimate(lines, "review", "app", "claude") == (None, None, "")


def test_req550_gate_type_ignores_agents():
    assert platform_estimates.estimate([_agent()], "merge", "app", "") == (None, None, "")


def _noted(source, work="implement", gate=False, mem=625, cores=1.0):
    return pool.Need(work, "app", "claude", gate, mem, cores, source)


@pytest.mark.parametrize(
    "source, gate, text",
    [
        ("work", False, "(estimate from implement runs of any tool)"),
        ("type", False, "(estimate from agent runs)"),
        ("type", True, "(estimate from gate runs)"),
        ("", False, None),
    ],
)
def test_req551_memory_reason_names_source(harness, source, gate, text):
    h = harness(memory_reserve_mb=512)
    with h.adm.admit(_need(mem=1000, gate=False), "A: agent run"):
        entered, _ = h.start(_noted(source, gate=gate))
        h.waiting()
        assert not entered.is_set()
        if text is None:
            assert h.logs[0].endswith("memory: need 625 MB, free 800 MB above reserve 512 MB")
        else:
            assert f"memory: need 625 MB {text}, free 800 MB" in h.logs[0]


def test_req551_cpu_reason_names_source(harness):
    h = harness(cpu_target=90, max_gates=3)
    h.reading = pool.Readings(None, None, 10.5, 12)
    with h.adm.admit(_need(cores=1, gate=False), "A: agent run"):
        entered, _ = h.start(_noted("type", gate=True, cores=3.0))
        h.waiting()
        assert not entered.is_set()
        assert len(h.logs) == 1
        assert (
            "cpu: busy 10.5 of 12 cores, need 3.0 (estimate from gate runs), target 90 %"
            in h.logs[0]
        )


def test_req551_admitted_fallback_logs_nothing(harness):
    h = harness(memory_reserve_mb=512)
    with h.adm.admit(_need(mem=1000, gate=False), "A: agent run"):
        entered, _ = h.start(_noted("work", mem=100))
        assert entered.wait(5), h.logs
        assert h.logs == []


def test_req550_new_tool_key_under_load(harness):
    h = harness(memory_reserve_mb=512)
    h.reading = pool.Readings(3000, 0, 0, 12)
    mem, cores, source = platform_estimates.estimate([_agent(mem=100)], "review", "app", "claude")
    need = pool.Need("review", "app", "claude", False, mem, cores, source)
    with h.adm.admit(_need(mem=500, gate=False), "A: agent run"):
        with h.adm.admit(_need(mem=500, gate=False), "B: agent run"):
            with h.adm.admit(_need(mem=500), "C: attempt gate"):
                entered, _ = h.start(need)
                assert entered.wait(5)
    assert source == "work"


def test_req644_pool_names_core_types_and_has_no_reason():
    from beads_orch.core.admission import Readings as CoreReadings
    from beads_orch.core.admission import ResourceNeed

    assert pool.Need is ResourceNeed
    assert pool.Readings is CoreReadings
    assert not hasattr(pool.Admission, "_reason")


def test_gate_waits_lists_waiting_gates_of_tickets_in_queue_order(harness):
    h = harness(max_gates=1)
    held = pool.Need("merge", "app", "", True, 1500, 3, ticket="app-1")
    with h.adm.admit(held, "app-1: merge gate"):
        assert h.adm.gate_waits() == []  # a running start does not wait
        entered_a, _ = h.start(pool.Need("attempt", "app", "", True, 1500, 3, ticket="app-2"))
        h.waiting(1)
        entered_b, _ = h.start(pool.Need("attempt", "app", "", True, 1500, 3, ticket="app-3"))
        h.waiting(2)
        h.start(pool.Need("implement", "app", "tool", False, 1500, 3, ticket="app-4"))
        assert h.adm.gate_waits() == [("app", "app-2"), ("app", "app-3")]
        assert not entered_a.is_set() and not entered_b.is_set()
