"""Admission of a gate that gate_rules chose (beads-orch-sm5bo): its own estimate and source."""

from __future__ import annotations

from dataclasses import replace

import pytest

from beads_orch.app import pool
from beads_orch.core.admission import rule_work
from beads_orch.platform import estimates as platform_estimates
from beads_orch.platform import journal
from beads_orch.platform.estimates import COMMAND_DEFAULT_CORES, COMMAND_DEFAULT_MB
from tests.unit import test_pool

_gate, _need, _write = test_pool._gate, test_pool._need, test_pool._write
harness = test_pool.harness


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


@pytest.mark.parametrize(
    ("mem", "cores", "light"),
    [(511, 0.9, True), (512, 0.9, False), (511, 1.0, False), (100, 2.0, False)],
)
def test_rule_gate_admission_estimate_light_limits_are_strict(
    tmp_path, monkeypatch, mem, cores, light
):
    work = rule_work("merge", ("docs",), "mkdocs build")
    # the estimate is the peak rss and cpu_s per second, both with a 1.25 headroom
    own = _gate(
        stage="merge",
        rules=["docs"],
        admission=work,
        peak_rss_mb=mem / 1.25,
        cpu_s=cores * 8 / 1.25,
    )
    own["duration_s"] = 8
    _, need = _rule_need(tmp_path, monkeypatch, [own], declared=False)
    assert (need.mem_mb, round(need.cores, 4)) == (mem, cores)
    assert need.light is light


def test_rule_gate_admission_estimate_waiting_reasons_name_estimate_and_source(harness):
    h = harness(cpu_target=90, gate_cpu_target=80, max_gates=1)
    h.reading = pool.Readings(1800, 0, 0, 10)
    work = rule_work("merge", ("docs",), "mkdocs build")
    rule = pool.Need(work, "app", "", True, 600, 1.5, source="history")
    note = " (rule gate estimate 600 MB, 1.5 cores, history)"
    with h.adm.admit(_need(cores=3.0), "A: merge gate"):
        h.start(rule, "B: docs gate")
        h.waiting_reasons({"B: docs gate": f"max_gates 1 reached{note}"})
    h = harness(cpu_target=90, gate_cpu_target=80, max_gates=1)  # a second, independent pool
    unknown = pool.Need(work, "app", "", True, None, None, source="full-gate fallback")
    with h.adm.admit(_need(cores=3.0), "C: merge gate"):
        h.start(
            unknown,
            "D: docs gate",
        )
        h.waiting_reasons(
            {
                "D: docs gate": "max_gates 1 reached (rule gate estimate ? MB, ? cores, "
                "full-gate fallback)"
            }
        )
