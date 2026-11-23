"""bd calls per loop pass for an open change of N members, per pass and per call site (REQ-569).

A workspace with one open change, an archive request standing on its epic and the epic flagged
P1 must read the members in constant bd calls on EVERY pass (beads-orch-2hx91, fixed by
beads-orch-2hx91.4), so a per-member read on any pass fails these tests.

Recorded diagnosis of beads-orch-2hx91, measured before beads-orch-2hx91.4 on complete
`orch run --once` passes (first pass, then second pass):

    N=0 (idle)  4 calls/pass: list x3 (recovery._claimed_in_progress, recovery._orphaned_in_progress,
                merges._merge_queues), ready x1 (order.read_ready)
    N=2         9 calls, then 8
    N=12        19 calls, then 18

The site that grew with N was propagation.merge_parent's member reads (one `bd show <id>` per
member, every pass while the request stands). The constant sites are propagation._apply_one
(target read), propagation.merge_parent (epic read), specs._closed (one per change) and, on the
first pass only, the one priority update.

Call-site attribution is done here, by wrapping the bd adapter's `_run`; production keeps no
per-site counter, so the journal's `bd-calls` contract is unchanged.
"""

from __future__ import annotations

import json
import traceback
from collections import Counter

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import propagation
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("tracker")

SHOW_BOUND = 4  # per pass: fixed sites only (target, epic+members batch, specs._closed)
CALL_BOUND = 12  # per pass, every verb: the fixed sites plus a small margin


@pytest.fixture
def ws(workspace):
    return workspace(single=True)


def _state_file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _seed(ws, **sections):
    f = _state_file(ws)
    f.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    doc.update(sections)
    f.write_text(json.dumps(doc), encoding="utf-8")


def _ticket(ws, prio, parent=None):
    args = ["create", "T", "-t", "task", "-p", str(prio)]
    if parent:
        args += ["--parent", parent]
    return ws.bd("app", *args)["id"]


def _prio(ws, tid):
    return ws.issues("app")[tid]["priority"]


def _calls(log):
    if not log.exists():
        return []
    return [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]


def _flagged_change(ws, members):
    """An open change of `members` open tickets, its epic flagged P1, an archive request standing."""
    epic = _ticket(ws, 2)
    ids = [_ticket(ws, 3, epic) for _ in range(members)]
    arc = _ticket(ws, 3, epic)
    ws.bd("app", "update", epic, "--priority", "1")
    change = {
        "app:openspec/changes/x": {
            "format": "openspec",
            "epic": epic,
            "tickets": {t: [] for t in [epic, *ids]},
        }
    }
    request = {
        f"app:{arc}": {
            "db": "app",
            "ticket": arc,
            "role": "archive",
            "parent": epic,
            "sources": [],
            "at": "2026-11-07T10:00:00Z",
        }
    }
    return epic, ids, arc, change, request


def _two_passes(ws, log, members):
    """Run two complete passes; return the member ids, the archive ticket and the calls per pass."""
    _epic, ids, arc, change, request = _flagged_change(ws, members)
    _seed(ws, specs=change, carries=request)  # replaces what an earlier size left standing
    per_pass = []
    for _ in range(2):  # the second pass reads the standing request again
        start = len(_calls(log))
        ws.orch("run", "--once")
        per_pass.append(_calls(log)[start:])
    return ids, arc, per_pass


def _single_positions(calls, ids):
    """Positions in `ids` of the members named alone by a `show` call."""
    return [ids.index(a[1]) for a in calls if a[0] == "show" and len(a) == 2 and a[1] in ids]


def _verbs(calls):
    return dict(sorted(Counter(a[0] for a in calls).items()))


@pytest.fixture
def log(ws, monkeypatch, tmp_path):
    path = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(path))
    return path


def test_req569_bd_calls_per_pass_do_not_grow_with_the_members(ws, log):
    counts = {}
    singles = {}
    for members in (2, 12):
        ids, arc, per_pass = _two_passes(ws, log, members)
        for n, calls in enumerate(per_pass, 1):
            shows = [a for a in calls if a[0] == "show"]
            assert len(shows) <= SHOW_BOUND, (members, n, _verbs(calls), shows)
            assert len(calls) <= CALL_BOUND, (members, n, _verbs(calls), calls)
            # the members are read in one batch, never one by one: at most one `show` names a
            # single member, the one allowed member read, specs._closed's per-change completion
            # check (short-circuits on the first member; authorized by beads-orch-2hx91.7)
            single = _single_positions(calls, ids)
            assert len(single) <= 1, (members, n, single)
            # merge_parent reads the epic and all members with one `show` naming them all
            batched = [a for a in calls if a[0] == "show" and set(ids) <= set(a[1:])]
            assert len(batched) == 1, (members, n, calls)
        assert _prio(ws, arc) == 1  # the flag still reaches the archive ticket
        counts[members] = [_verbs(p) for p in per_pass]
        # the one allowed single-member read is the same member (by position) on the same pass at
        # both sizes; N per-member reads would differ
        singles[members] = [_single_positions(p, ids) for p in per_pass]
    # the same bd calls per pass at any change size
    assert counts[2] == counts[12], counts
    assert singles[2] == singles[12], singles


def _site(stack):
    """module:function of the nearest frame outside adapters/beads/ and outside this test."""
    for fr in reversed(stack[:-1]):
        name = fr.filename.replace("\\", "/")
        if "/adapters/beads/" in name or name.endswith("test_bd_calls_per_pass.py"):
            continue
        mod = (
            name.rsplit("/beads_orch/", 1)[-1][:-3].replace("/", ".")
            if "/beads_orch/" in name
            else name
        )
        return f"{mod}:{fr.name}"
    return "?"


def _apply_sites(ws, monkeypatch, members):
    """The bd calls of one `propagation.apply` as (show calls, {(site, verb): n}, take_counts)."""
    _epic, _ids, _arc, change, request = _flagged_change(ws, members)
    _seed(ws, specs=change, carries=request)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.setattr(C, "data", ws.sys / ".orchestra", raising=False)
    monkeypatch.setattr(C, "state_file", _state_file(ws), raising=False)
    sites: Counter = Counter()
    original = beads._run

    def run(db, argv, **kw):
        sites[(_site(traceback.extract_stack()), argv[0])] += 1
        return original(db, argv, **kw)

    monkeypatch.setattr(beads, "_run", run)
    beads.set_counting(True)
    try:
        propagation.apply(json.loads(_state_file(ws).read_text(encoding="utf-8")))
        taken = beads.take_counts()
    finally:
        beads.set_counting(False)
    return taken["app"]["calls"], dict(sorted(sites.items()))


def test_req569_bd_calls_by_call_site(ws, monkeypatch):
    small = _apply_sites(ws, monkeypatch, 2)
    large = _apply_sites(ws, monkeypatch, 12)
    table = f"N=2: {small}\nN=12: {large}"
    assert small[0].get("show", 0) == large[0].get("show", 0), table
    assert small == large, table  # the same bd calls from the same sites at any size
    members_read = [
        n
        for (site, verb), n in large[1].items()
        if site.endswith("propagation:merge_parent") and verb == "show"
    ]
    assert members_read == [1], table  # merge_parent reads the epic and members in one show
