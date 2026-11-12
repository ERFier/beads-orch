"""Security and edge cases the run and ranking repositories keep (ADR-0135 "Invariants").

REQ-625, REQ-627, REQ-628, REQ-629, REQ-630, REQ-631: stored run data is untrusted. It reads into
records without raising, ids and names pass their checks before they are stored or shown, caps
hold, a stale write never lands, and no stored field becomes a step command or argument.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import json
from pathlib import Path

import pytest

import beads_orch
from beads_orch.app import candidates as cand
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core import candidates
from beads_orch.core.dispatch import check_change_name
from beads_orch.core.units import (
    PARKED_MAX,
    PROPOSED_MAX,
    RankingRecord,
    StaleRecord,
)
from beads_orch.store import ranking as store_ranking
from beads_orch.store import runs as runs_mod
from beads_orch.store._fields import _LOGGED
from beads_orch.store.ranking import ranking
from beads_orch.store.runs import MESSAGE_MAX, UNRELEASED_MAX, runs

DB = "db"
HOSTILE = [
    "1.0; rm -rf /",
    "$(touch pwned)",
    "`id`",
    "a|b",
    "a&b",
    "a\nb",
    "a b",
    "../x",
    "--flag",
    "a'b",
    'a"b',
    "",
]
HOSTILE_IDS = ["x-1; rm", "$(id)", "-rf", "a\nb", "a b", "", "x-1\n", "a|b", "a`id`", 5, ["x-1"]]
SRC = Path(beads_orch.__file__).parent


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(cand, "all_dbs", lambda: ["x", "y"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x", "y"])
    store_ranking._warned_versions.clear()
    _LOGGED.clear()
    runs_mod._WARNED_VERSION.clear()


def _entry(**kw):
    base = {"v": 1, "run": "r1", "steps": ["a", "b"], "index": 0, "state": "running"}
    return {**base, **kw}


def _ctx(record):
    return pipeline.StepContext(
        db=DB,
        step="command:x",
        arg="x",
        index=0,
        entry={},
        data={},
        cfg={},
        s={},
        now=None,  # type: ignore[arg-type]
        record=record,
    )


@pytest.mark.req("REQ-625")
@pytest.mark.parametrize("bad", HOSTILE)
def test_req625_hostile_version_tag_name_read_but_render_refuses(bad, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: Path("/srv/repo"))
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: Path("/srv/repo"))
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: Path("/srv/repo"))
    s = {"pipeline": {DB: _entry(version=bad, tag=bad, name=bad)}}
    rec = runs(s).run("pipeline", DB)
    assert (rec.release_version, rec.tag, rec.name) == (bad, bad, bad)
    vals = pipeline.values(_ctx(rec))
    for field in ("version", "tag", "change"):
        with pytest.raises(ValueError):
            pipeline.render(f"echo {{{field}}}", vals)


@pytest.mark.req("REQ-625")
@pytest.mark.parametrize("bad", HOSTILE_IDS)
def test_req625_hostile_ticket_ids_read_as_none(bad):
    proposal = {"change": "c", "folder": "c", "ticket": bad, "change_ticket": bad, "candidates": []}
    s = {
        "pipeline": {
            DB: _entry(
                ticket=bad,
                change_ticket=bad,
                proposal=proposal,
                proposed=[{"change": "c", "candidates": [], "ticket": bad, "change_ticket": bad}],
            )
        }
    }
    rec = runs(s).run("pipeline", DB)
    assert rec.ticket is None and rec.change_ticket is None
    assert rec.proposal is None  # a proposal whose ticket is not an id is not read
    assert rec.history[0].ticket is None and rec.history[0].change_ticket is None


@pytest.mark.req("REQ-625")
@pytest.mark.parametrize("bad", [b for b in HOSTILE if b != ""] + ["archive", "a/b"])
def test_req625_hostile_change_names_are_refused_and_not_kept_as_work(bad):
    with pytest.raises(ValueError):
        check_change_name(bad)
    ok = {"ticket": "t-1", "name": "good", "run": "0123456789ab"}
    inflight = {"name": bad, "key": f"{DB}:x", "change_ticket": None, "plan": "t-1"}
    s = {
        "pipeline": {
            DB: _entry(
                unreleased=[{**ok, "name": bad}, ok],
                in_flight=[{**inflight, "run": "0123456789ab"}],
                # a proposal change/folder is data; the consumers call check_change_name
                proposal={"change": bad, "folder": bad, "ticket": "t-1", "candidates": []},
                parked=[
                    {
                        "run": "r",
                        "batch": bad,
                        "at": "t",
                        "proposal": {
                            "change": "c",
                            "folder": "c",
                            "ticket": "t-1",
                            "candidates": [],
                        },
                    }
                ],
            )
        }
    }
    repo = runs(s)
    rec = repo.run("pipeline", DB)
    assert [u["name"] for u in rec.unreleased] == ["good"]
    assert rec.in_flight == ()
    # a parked batch name has its own rule, NAME_RE; "archive" is a valid batch name
    assert (rec.parked_proposals == ()) == (candidates.NAME_RE.fullmatch(bad) is None)
    assert rec.proposal is not None and rec.proposal.change == bad
    with pytest.raises(ValueError):
        check_change_name(rec.proposal.change)
    # writing the record back stores no hostile name in unreleased, in_flight or parked
    repo.put(rec.evolve(message="again"))
    dumped = json.dumps(s["pipeline"][DB]["unreleased"] + s["pipeline"][DB]["in_flight"])
    assert json.dumps(bad) not in dumped
    assert [p["batch"] for p in s["pipeline"][DB]["parked"]] == (
        ["archive"] if bad == "archive" else []
    )


@pytest.mark.req("REQ-628")
def test_req628_repo_outside_configured_databases_is_dropped():
    s = {
        "candidates": {
            "v": 1,
            "db": "gone",
            "where": {"x-1": "x", "x-2": "gone", "x-3": "../etc"},
            "bug_where": {"x-4": "y", "x-5": "gone", "x-6": ""},
        }
    }
    rec = ranking(s).ranking()
    assert rec.db is None
    assert rec.where == {"x-1": "x"}
    assert rec.bug_where == {"x-4": "y"}
    s["candidates"]["db"] = "x"
    assert ranking(s).ranking().db == "x"


@pytest.mark.req("REQ-628")
def test_req628_hostile_candidate_key_fails_key_re_and_hostile_ids_drop():
    bad_keys = ["batch:Bad Name", "batch:a;b", "hk:01", "tr:99999", "--all", "batch:", "x\n"]
    for k in bad_keys:
        assert candidates.KEY_RE.fullmatch(k) is None
    s = {
        "candidates": {
            "v": 1,
            "applied": ["batch:ok", *bad_keys, 5],
            "asked": ["x-1", *[b for b in HOSTILE_IDS if isinstance(b, str)]],
            "where": {b: "x" for b in HOSTILE_IDS if isinstance(b, str)} | {"x-1": "x"},
        }
    }
    rec = ranking(s).ranking()
    assert rec.applied == ("batch:ok",)
    assert rec.asked == ("x-1",)
    assert rec.where == {"x-1": "x"}


@pytest.mark.req("REQ-627")
def test_req627_stale_run_put_raises_and_leaves_section_unchanged():
    s = {"pipeline": {DB: _entry(record_version=3)}, "release_pipeline": {DB: _entry()}}
    repo = runs(s)
    rec = repo.run("pipeline", DB)
    before = json.dumps(s, sort_keys=True)
    ahead = dataclasses.replace(rec, version=rec.version + 2)
    for stale in (rec, ahead, dataclasses.replace(rec, version=1)):
        with pytest.raises(StaleRecord):
            repo.put(stale)
        assert json.dumps(s, sort_keys=True) == before
    nxt = rec.evolve(index=1)
    repo.put(nxt)  # the next version still lands
    with pytest.raises(StaleRecord):
        repo.put(nxt)  # now stale: the write moved the entry on


@pytest.mark.req("REQ-628")
def test_req628_stale_ranking_put_raises_and_leaves_section_unchanged():
    s = {"candidates": {"v": 1, "record_version": 2, "at": "t0", "ticket": "x-1"}}
    repo = ranking(s)
    before = json.dumps(s, sort_keys=True)
    for version in (1, 2, 5):
        with pytest.raises(StaleRecord):
            repo.put(RankingRecord(version=version, at="t1", ticket="x-9"))
        assert json.dumps(s, sort_keys=True) == before


@pytest.mark.req("REQ-627")
def test_req627_no_caller_swallows_stale_record():
    """`StaleRecord` is never caught to hide a write (design "Invariants").

    The only handlers are the two first-write retries of an absent entry (`put_ranking`,
    `pipeline._put`): each writes the record again as version 1, so the write is not lost. Any
    other handler, or one that does not write again or re-raise, fails this test.
    """
    found = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler) or node.type is None:
                continue
            names = {n.id for n in ast.walk(node.type) if isinstance(n, ast.Name)} | {
                n.attr for n in ast.walk(node.type) if isinstance(n, ast.Attribute)
            }
            if "StaleRecord" not in names:
                continue
            body = ast.Module(body=node.body, type_ignores=[])
            puts = [
                n
                for n in ast.walk(body)
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "put"
            ]
            reraises = [n for n in ast.walk(body) if isinstance(n, ast.Raise)]
            assert puts or reraises, f"{path.relative_to(SRC)}:{node.lineno} swallows StaleRecord"
            found.append(path.name)
    assert sorted(found) == ["candidates.py", "run.py"]


@pytest.mark.req("REQ-625")
def test_req625_oversized_lists_are_cut_at_their_caps():
    n = 500
    ids = [f"t-{i}" for i in range(n)]
    proposal = {"change": "c", "folder": "c", "ticket": "t-1", "candidates": []}
    s = {
        "pipeline": {
            DB: _entry(
                proposed=[{"change": f"c{i}", "candidates": []} for i in range(n)],
                parked=[
                    {"run": "r", "batch": "b", "at": "t", "proposal": proposal} for _ in range(n)
                ],
                in_flight=[
                    {
                        "name": f"c{i}",
                        "key": f"{DB}:{i}",
                        "change_ticket": None,
                        "plan": "t-1",
                        "run": "0123456789ab",
                    }
                    for i in range(n)
                ],
                unreleased=[
                    {"ticket": t, "name": f"c{i}", "run": "0123456789ab"} for i, t in enumerate(ids)
                ],
            )
        },
        "release_pipeline": {DB: _entry(pending={"by": ids, "at": "t"}, by=ids)},
    }
    repo = runs(s)
    p, r = repo.run("pipeline", DB), repo.run("release", DB)
    assert len(p.history) == PROPOSED_MAX and p.history[-1].change == f"c{n - 1}"
    assert len(p.parked_proposals) == PARKED_MAX
    assert len(p.in_flight) == 20
    assert len(p.unreleased) == UNRELEASED_MAX and p.unreleased[-1]["ticket"] == ids[-1]
    assert r.pending is not None and len(r.pending.by) == 20 and len(r.by) == 20


@pytest.mark.req("REQ-628")
def test_req628_oversized_asked_is_cut():
    s = {"candidates": {"v": 1, "asked": [f"x-{i}" for i in range(candidates.ASKED_MAX + 100)]}}
    rec = ranking(s).ranking()
    assert (
        len(rec.asked) == candidates.ASKED_MAX and rec.asked[-1] == f"x-{candidates.ASKED_MAX + 99}"
    )


@pytest.mark.req("REQ-629")
def test_req629_message_is_cleaned_and_cut():
    raw = "ok\x1b[31m red\x00\nsecond line " + "z" * 1000
    s = {"pipeline": {DB: _entry(message=raw)}}
    msg = runs(s).run("pipeline", DB).message
    assert len(msg) <= MESSAGE_MAX
    assert "\n" not in msg and "\x1b" not in msg and "\x00" not in msg


@pytest.mark.req("REQ-630")
def test_req630_extra_fields_are_data_never_step_commands(monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: Path("/srv/repo"))
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: Path("/srv/repo"))
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: Path("/srv/repo"))
    payload = "$(touch pwned); {version}"
    s = {
        "pipeline": {
            DB: _entry(
                version="1.0.0",
                tag="v1.0.0",
                name="chg",
                command=payload,
                args=[payload],
                future={"cmd": payload},
            )
        }
    }
    repo = runs(s)
    rec = repo.run("pipeline", DB)
    assert rec.extra["command"] == payload
    # placeholder values are the four orch-owned names, whatever extra holds
    vals = pipeline.values(_ctx(rec))
    assert set(vals) == {"version", "tag", "change", "repo"}
    assert payload not in "".join(v for v in vals.values() if v)
    # the extra field is written back byte for byte as data
    before = copy.deepcopy(s["pipeline"][DB])
    repo.put(rec.evolve(message="again"))
    after = s["pipeline"][DB]
    assert after["command"] == before["command"] and after["args"] == before["args"]
    assert after["future"] == before["future"]
    # a template cannot reach it
    for tpl in ("{command}", "{args}", "{future}", "{extra}"):
        with pytest.raises(ValueError):
            pipeline.render(tpl, vals)
