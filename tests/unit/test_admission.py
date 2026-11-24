"""The admission manager decides from plain facts (ADR-0138, REQ-642 to REQ-644)."""

from __future__ import annotations

import pytest

from beads_orch.core.admission import (
    CLASS_OF,
    AdmissionClass,
    Readings,
    ResourceLimits,
    ResourceNeed,
    StartRequest,
)
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.services.admission import (
    RELEASE_HOLD,
    AdmissionFacts,
    AdmissionManager,
    Drain,
    Pause,
    RepoSlots,
    SlotUnit,
    Wip,
    change_merge_priority,
    holds_gates,
    is_release_gate,
    rank_key,
)

M = AdmissionManager()
DRAIN = Drain("ops", "2026-11-06T00:00:00Z", "upgrade")
PAUSED = {"openai": "12:00"}


def req(kind=UnitKind.TICKET, **kw):
    return StartRequest(kind, "app", **kw)


def slots(held=("a",), waiting=(), limit=1):
    return {"app": RepoSlots(limit, tuple(held), tuple(waiting))}


def bug(name, priority=2, since=None, expedited=False):
    return SlotUnit(f"app:{name}", name, UnitKind.BUG_BATCH, priority, since, expedited)


def need(gate=False, mem=100.0, cores=1.0, work="w", **kw):
    return ResourceNeed(work, "r", "claude", gate, mem, cores, **kw)


READ = Readings(mem_available_mb=10000, swap_used_mb=0, load1=0.0, cpus=8)


def test_req642_expedite_skips_the_limits_not_the_pauses():
    facts = AdmissionFacts(paused_providers=PAUSED, wip_limit=1, wip=lambda: Wip(review=["x"]))
    expedited = req(expedited=True, stage=4, providers=("openai",))
    refusal = M.decide(expedited, facts)
    assert refusal is not None and refusal.code == "provider-paused"
    assert refusal.detail == "openai until 12:00"
    assert M.decide(expedited, AdmissionFacts(wip_limit=1)) is None
    assert M.room(facts) == 0  # the room is no per-request check; expedite does not use it


def test_req642_change_slot_before_wip():
    facts = AdmissionFacts(
        wip_limit=1, wip=lambda: Wip(review=["x"]), slots=slots(held=("a", "b"), limit=3)
    )
    refusal = M.decide(req(UnitKind.BUG_BATCH, waiting_record=True), facts)
    assert M.room(facts) == 0
    assert refusal is not None and refusal.code == "change-slot"
    assert refusal.detail == "waiting for a change slot: 2 of 3"


def test_req642_pass_wide_hold():
    facts = AdmissionFacts(paused=Pause("ops", "12:00", "x"), schedule_hold=frozenset({"merges"}))
    refusal = M.hold("tickets", facts)
    assert refusal is not None and refusal.code == "paused"
    assert M.hold("merges", AdmissionFacts(schedule_hold=frozenset({"merges"}))) is not None
    assert M.hold("merges", facts) is not None
    assert M.hold("pipeline", facts) is None  # `pipeline` is not held by a pause or a drain
    assert M.hold("tickets", AdmissionFacts()) is None
    sched = M.hold("tickets", AdmissionFacts(schedule_hold=frozenset({"tickets"})))
    assert sched is not None and sched.code == "schedule-hold"
    assert M.hold("summary", AdmissionFacts(drain=DRAIN)).code == "drain"  # type: ignore[union-attr]


def test_req643_parity_row_every_kind_has_one_class():
    assert set(CLASS_OF) == set(UnitKind)
    assert all(isinstance(c, AdmissionClass) for c in CLASS_OF.values())
    by = {c: {k for k, v in CLASS_OF.items() if v is c} for c in AdmissionClass}
    assert by[AdmissionClass.NEW_WORK] == {UnitKind.TICKET, UnitKind.WORK_PACKAGE}
    assert by[AdmissionClass.CHANGE_SLOT] == {
        UnitKind.CHANGE,
        UnitKind.MINI_CHANGE,
        UnitKind.BUG_BATCH,
    }
    assert by[AdmissionClass.CHANGE_START] == {
        UnitKind.PIPELINE_RUN,
        UnitKind.RANKING,
        UnitKind.PROPOSAL,
    }
    assert len(by[AdmissionClass.FINISHING]) == 5


def test_req643_new_kind_without_a_class_names_the_kind(monkeypatch):
    from tests.unit import test_architecture_parity as parity

    partial = {k: v for k, v in CLASS_OF.items() if k is not UnitKind.RANKING}
    monkeypatch.setattr(parity, "CLASS_OF", partial)
    with pytest.raises(KeyError, match="ranking"):
        parity.admission_class(UnitKind.RANKING)


def test_req644_second_gate_waits():
    limits = ResourceLimits(max_gates=1)
    why = M.resource(need(gate=True), [need(gate=True)], limits, READ, False)
    assert why == "max_gates 1 reached"


def test_req644_gate_share():
    limits = ResourceLimits(max_gates=4, gate_cpu_target=50)
    running = [need(gate=True, cores=3.0)]
    why = M.resource(need(gate=True, cores=2.0), running, limits, READ, False)
    assert why == "cpu: gates 3.0 of 4.0 cores, need 2.0, gate share 50 %"


def test_req644_nothing_runs_admits():
    limits = ResourceLimits(memory_reserve_mb=500, cpu_target=50)
    assert M.resource(need(mem=None, cores=None), [], limits, READ, False) == ""
    why = M.resource(need(mem=None, cores=None), [need()], limits, READ, False)
    assert why == "no estimate yet, waits until nothing else runs"


def test_req673_release_first():
    merge_gate = need(gate=True, work="merge")
    agent = need()
    release_a = need(gate=True, work="release")
    release_b = need(gate=True, work="release")
    attempt = need(gate=True, work="attempt")
    waiting = [merge_gate, agent, release_a, release_b, attempt]
    assert M.order(waiting) == [2, 3, 0, 1, 4]
    assert M.order([need(), need(gate=True, work="attempt")]) == [0, 1]
    assert M.order([]) == []
    assert is_release_gate(release_a) and not is_release_gate(agent)
    assert not is_release_gate(need(gate=True, work="merge"))


def test_expedited_gate_goes_before_other_gates_after_release():
    a = need(gate=True, work="attempt")
    b = need(gate=True, work="attempt")
    fast = need(gate=True, work="attempt", expedited=True)
    release = need(gate=True, work="release")
    assert M.order([a, b, fast]) == [2, 0, 1]
    assert M.order([a, fast, release, b]) == [2, 1, 0, 3]
    assert M.order([need(expedited=True), fast]) == [1, 0]  # an agent run is not reordered


def test_req674_hold_reasons():
    holding = [
        "max_gates 2 reached",
        "cpu: gates 4.0 of 3.6 cores, need 4.4, gate share 60 %",
    ]
    not_holding = [
        "",
        "memory: need 100 MB, free 50 MB above reserve 500 MB",
        "swap use growing",
        "cpu: busy 6.0 of 8 cores, need 1.0, target 50 %",
        "no estimate yet, waits until nothing else runs",
        "waiting for earlier start",
    ]
    assert [holds_gates(r) for r in holding] == [True, True]
    assert [holds_gates(r) for r in not_holding] == [False] * len(not_holding)


def test_req674_resource_holds_other_gates():
    limits = ResourceLimits(max_gates=4)
    for work in ("attempt", "rerun", "merge", "pipeline"):
        gate = need(gate=True, work=work)
        assert M.resource(gate, [], limits, READ, False, release_waits=True) == RELEASE_HOLD
    assert M.resource(need(), [], limits, READ, False, release_waits=True) == ""
    release = need(gate=True, work="release")
    limits = ResourceLimits(max_gates=1)
    why = M.resource(release, [need(gate=True)], limits, READ, False, release_waits=True)
    assert why == "max_gates 1 reached"


def test_req644_tool_limit_memory_swap_and_cpu_target_in_order():
    limits = ResourceLimits(memory_reserve_mb=500, cpu_target=50)
    assert (
        M.resource(need(tool_limit=1), [need()], limits, READ, False)
        == "tool claude at max_parallel 1"
    )
    low = Readings(1000, 0, 0.0, 8)
    running = [need(mem=300.0, rss_mb=100.0)]
    why = M.resource(need(mem=400.0, source="type"), running, limits, low, False)
    assert why == (
        "memory: need 400 MB (estimate from agent runs), free 800 MB above reserve 500 MB"
    )
    assert M.resource(need(mem=1.0), running, limits, READ, True) == "swap use growing"
    busy = Readings(10000, 0, 3.5, 8)
    why = M.resource(need(cores=1.0), [need()], limits, busy, False)
    assert why == "cpu: busy 3.5 of 8 cores, need 1.0, target 50 %"


def test_decide_order_drain_before_provider_before_slot():
    facts = AdmissionFacts(drain=DRAIN, paused_providers=PAUSED, slots=slots(held=("a",), limit=1))
    r = req(UnitKind.CHANGE, new=True, asks_slot=True, providers=("openai",), key="app:c")
    assert M.decide(r, facts).code == "drain"  # type: ignore[union-attr]
    no_drain = AdmissionFacts(paused_providers=PAUSED, slots=facts.slots)
    assert M.decide(r, no_drain).code == "provider-paused"  # type: ignore[union-attr]
    assert M.decide(r, AdmissionFacts(slots=facts.slots)).code == "change-slot"  # type: ignore[union-attr]
    assert M.decide(r, AdmissionFacts()) is None


def test_expedite_skips_the_change_slot():
    facts = AdmissionFacts(slots=slots(held=("a",), limit=1))
    asks = req(UnitKind.CHANGE, new=True, asks_slot=True, key="app:c")
    assert M.decide(asks, facts) is not None
    assert M.decide(StartRequest(**{**asks.__dict__, "expedited": True}), facts) is None
    waiting = req(UnitKind.BUG_BATCH, waiting_record=True, expedited=True)
    assert M.decide(waiting, facts) is None


def test_waiting_unit_that_ranks_first_holds_a_slot_request():
    facts = AdmissionFacts(slots=slots(held=(), waiting=[bug("b", priority=0)], limit=2))
    plan = req(UnitKind.CHANGE, asks_slot=True, key="app:p", priority=1)
    refusal = M.decide(plan, facts)
    assert (
        refusal is not None and refusal.detail == "waiting for a change slot: 0 of 2 in flight ()"
    )
    first = req(
        UnitKind.CHANGE, asks_slot=True, key="app:p", priority=0, since="2026-01-01T00:00:00Z"
    )
    assert M.decide(first, facts) is None
    own = req(UnitKind.BUG_BATCH, asks_slot=True, key="app:b", priority=0)
    assert M.decide(own, facts) is None


def test_room_counts_started_and_skips_merging():
    wip = Wip(review=["a"], queued=["b"], running_new=["c"], merging=["m"])
    facts = AdmissionFacts(wip_limit=5, wip=lambda: wip)
    assert M.room(facts) == 2
    assert M.room(facts, frozenset({"c", "m"})) == 2  # merging (REQ-576) and counted: no change
    assert M.room(facts, frozenset({"n"})) == 1
    assert M.room(AdmissionFacts(wip_limit=1, wip=lambda: wip)) == 0


def test_room_with_wip_limit_zero_reads_no_tickets():
    def boom() -> Wip:
        raise AssertionError("must stay lazy")

    assert M.room(AdmissionFacts(wip_limit=0, wip=boom)) > 1000


def test_grant_order_priority_since_key_and_expedite_first():
    waiting = [
        bug("late", 1, "2026-01-02T00:00:00Z"),
        bug("early", 1, "2026-01-01T00:00:00Z"),
        bug("urgent", 0, "2026-01-03T00:00:00Z"),
        bug("marked", 4, None, expedited=True),
    ]
    facts = AdmissionFacts(slots=slots(held=("a",), waiting=waiting, limit=3))
    names = [u.key for u in M.grant(facts)]
    assert names == ["marked", "urgent"]  # marked takes a slot past the order, one is left
    assert M.grant(facts)[0] == UnitRef(UnitKind.BUG_BATCH, "app", "marked")
    plan = SlotUnit("app:plan", "plan", UnitKind.CHANGE, 0, "2026-01-01T00:00:00Z")
    stop = AdmissionFacts(slots=slots(held=(), waiting=[plan, bug("x", 3)], limit=3))
    assert M.grant(stop) == []  # a waiting plan step that ranks first stops the grant
    assert M.grant(AdmissionFacts()) == []


def test_rank_key_and_change_merge_priority_moved_here():
    assert rank_key(1, "2026-01-01T00:00:00Z", "b") < rank_key(1, None, "a")
    assert rank_key(0, None, "z") < rank_key(1, "2026-01-01T00:00:00Z", "a")
    assert change_merge_priority(3, [1, "x", True], False) == 1
    assert change_merge_priority(None, [], False) == 2
    assert change_merge_priority(3, [], True) == 0


@pytest.mark.parametrize(
    ("request_", "refused"),
    [
        (req(UnitKind.TICKET, stage=4), True),
        (req(UnitKind.TICKET, stage=4, expedited=True), True),
        (req(UnitKind.WORK_PACKAGE, stage=4), True),
        (req(UnitKind.TICKET, stage=4, holds_slot=True), False),
        (req(UnitKind.TICKET, stage=3), False),
        (req(UnitKind.REVIEW, stage=1), False),
        (req(UnitKind.QUESTION), False),
        (req(UnitKind.ARCHIVE, new=True), False),
        (req(UnitKind.RESOLUTION, new=True), False),
        (req(UnitKind.RELEASE_RUN, new=True), False),
        (req(UnitKind.CHANGE, new=True), True),  # `plan`
        (req(UnitKind.CHANGE), False),  # a change merge
        (req(UnitKind.BUG_BATCH, new=True), True),
        (req(UnitKind.BUG_BATCH), False),  # a batch holding a slot
        (req(UnitKind.MINI_CHANGE, new=True), False),
        (req(UnitKind.PIPELINE_RUN, new=True), True),
        (req(UnitKind.PIPELINE_RUN), False),  # command and human steps
        (req(UnitKind.PROPOSAL, new=True), True),  # `propose` before the proposal exists
        (req(UnitKind.PROPOSAL), False),  # approve-proposal, close-candidates
        (req(UnitKind.RANKING, new=True), True),
        (req(UnitKind.RANKING), False),
    ],
)
def test_req646_drain_rules_per_admission_class(request_, refused):
    refusal = M.decide(request_, AdmissionFacts(drain=DRAIN))
    assert (refusal is not None) is refused
    if refused:
        assert refusal.code == "drain"  # type: ignore[union-attr]
    assert M.decide(request_, AdmissionFacts()) is None


def test_room_counts_gate_waits_behind_the_first():
    gated = (("t2", "feature/x"), ("t3", "feature/x"))
    facts = AdmissionFacts(wip_limit=2, wip=lambda: Wip(gated=gated))
    assert M.room(facts) == 0
    assert M.room(facts, frozenset({"t2"})) == 0  # counted once
    one = AdmissionFacts(wip_limit=2, wip=lambda: Wip(gated=gated[:1]))
    assert M.room(one) == 1


def test_gate_waits_text_names_the_targets():
    from beads_orch.services.admission import gate_waits_text

    assert gate_waits_text(()) == ""
    got = gate_waits_text((("a:1", "feature/x"), ("a:2", "feature/x"), ("a:3", "develop")))
    assert got == ", 3 gate waits behind the first (develop: 1, feature/x: 2)"


def test_stage_3_ticket_is_held_while_gate_waits_count_and_admitted_after(monkeypatch):
    from beads_orch.app import dispatch as app_dispatch
    from beads_orch.core import dispatch

    monkeypatch.setattr(app_dispatch, "stage", lambda c, s, rows: 3 if c.issue["id"] == "s3" else 4)
    s3 = dispatch.Candidate("app", {"id": "s3"}, "r", "k", 0, None)
    s4 = dispatch.Candidate("app", {"id": "s4"}, "r", "k", 1, None)
    ids = lambda got: [c.issue["id"] for c in got]  # noqa: E731
    # no counted gate wait: the room limits stage 4 only
    assert ids(app_dispatch.order([s3, s4], {}, [], [], lambda: 0, lambda: 0)) == ["s3"]
    # counted gate waits and no room: stage 3 is held as well
    assert ids(app_dispatch.order([s3, s4], {}, [], [], lambda: 0, lambda: 2)) == []
    # the first gate started, the count dropped: the stage-3 ticket is admitted
    assert ids(app_dispatch.order([s3, s4], {}, [], [], lambda: 1, lambda: 1)) == ["s3"]
    # an expedited ticket keeps its exemption
    mark = [{"db": "app", "kind": "ticket", "id": "s3", "since": "t"}]
    assert ids(app_dispatch.order([s3], {}, [], mark, lambda: 0, lambda: 2)) == ["s3"]


def test_admission_rule_gate_release_hold_and_swap_name_estimate_source():
    from beads_orch.core.admission import RULE_MARK

    work = f"merge{RULE_MARK}docs"
    gate = need(gate=True, mem=256.0, cores=0.5, work=work, source="declared-light")
    note = " (rule gate estimate 256 MB, 0.5 cores, declared-light)"
    limits = ResourceLimits(max_gates=4)
    why = M.resource(gate, [], limits, READ, False, release_waits=True)
    assert why == f"{RELEASE_HOLD}{note}"
    limits = ResourceLimits(memory_reserve_mb=500)
    why = M.resource(gate, [need()], limits, READ, True)
    assert why == f"swap use growing{note}"
