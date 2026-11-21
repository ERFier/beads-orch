"""The merge types and the gate runner adapter (REQ-621)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from beads_orch.app import gate as gates
from beads_orch.app.gate import TicketGate
from beads_orch.core.merge import (
    AfterEffects,
    ApprovalPolicy,
    ConflictHandling,
    MergeKind,
    MergeResult,
    MergeSpec,
)
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.ports.gate_runner import GateOutcome, GateRequest
from tests.unit.test_architecture_parity import MERGE_KINDS


def _spec(**over):
    args = dict(
        kind=MergeKind.TICKET_INTO_BASE,
        db="db",
        source="s",
        target="t",
        checkout=None,
        gate_scope="full",
        sync="base",
        approval=ApprovalPolicy(frozenset({"human"}), True),
        conflict=ConflictHandling(),
        after=AfterEffects("merged", "ticket"),
    )
    return MergeSpec(**{**args, **over})


def test_req621_spec_types_are_frozen_and_compare_by_value():
    assert _spec() == _spec() and _spec() != _spec(target="u")
    for obj, name in (
        (_spec(), "target"),
        (ApprovalPolicy(None, False), "approved"),
        (ConflictHandling(), "retries"),
        (AfterEffects("a", "b"), "what"),
        (MergeResult(True), "ok"),
    ):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(obj, name, 1)
    assert MergeResult(False, "why", "env").as_tuple() == (False, "why", "env")


@pytest.mark.parametrize("over", [{"gate_scope": "attempt"}, {"sync": "rebase"}, {"sync": "bogus"}])
def test_req621_bad_scope_or_sync_raises(over):
    with pytest.raises(ValueError):
        _spec(**over)


def test_gate_scope_none_and_sync_release_are_valid():
    spec = _spec(gate_scope="none", sync="release")
    assert (spec.gate_scope, spec.sync) == ("none", "release")


def test_integration_sync_and_detached_are_valid():
    spec = _spec(sync="integration", detached=True)
    assert spec.sync == "integration" and spec.detached is True
    assert _spec().detached is False


def test_req621_merge_kinds_match_the_parity_table():
    assert {k.value for k in MergeKind} == set(MERGE_KINDS)


@pytest.mark.parametrize(
    "gate, want",
    [
        ((True, "", ""), (True, None, "")),
        ((False, "red", "code"), (False, "code", "red")),
        ((False, "no env", "env"), (False, "env", "no env")),
    ],
)
def test_gate_runner_maps_the_legacy_gate(monkeypatch, gate, want):
    seen = {}

    def fake(s, db, tid, issue, path, **kw):
        seen.update(db=db, tid=tid, path=path, **kw)
        return gate

    monkeypatch.setattr(gates, "gate_of", fake)
    req = GateRequest(UnitRef(UnitKind.TICKET, "db", "t-1"), "full", "cmd", Path("/co"))
    out = TicketGate({}, "db", "t-1", {}, "main").run(req)
    assert isinstance(out, GateOutcome)
    assert (out.passed, out.failure, out.why) == want and out.seconds >= 0
    assert seen.pop("facts") == {}
    assert seen == {
        "db": "db",
        "tid": "t-1",
        "path": Path("/co"),
        "merge": True,
        "scope": "full",
        "changed_base": "refs/heads/main",
    }
