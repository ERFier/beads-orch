"""`orch status` sections for tickets in review and waiting (ADR-0021 Decision 5)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from beads_orch.app import readmodel
from beads_orch.app.cli import status
from beads_orch.platform.config import C
from beads_orch.services.readmodel import Need

pytestmark = pytest.mark.component("ops")

REPO = "csaf-toolkit"
HEADERS = ("In review:", "Ready to merge:", "Waiting for an answer:", "Waiting for a repo:")


def _ticket(ws, labels="", title="T"):
    return ws.bd(REPO, "create", title, "-t", "task", "-l", labels)["id"]


def _state(ws, **sections):
    f = ws.sys / ".orchestra" / "state.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(sections), encoding="utf-8")
    return f


def _question(ws, qid, **fields):
    d = ws.sys / ".orchestra" / "questions"
    d.mkdir(parents=True, exist_ok=True)
    q = {"id": qid, "db": REPO} | fields
    (d / f"{REPO}__{qid}.json").write_text(json.dumps(q), encoding="utf-8")


def test_in_review(workspace):
    ws = workspace()
    t = _ticket(ws, "awaiting-review")
    r1 = _ticket(ws)
    r2 = _ticket(ws)
    lonely = _ticket(ws, "awaiting-review")
    closed = _ticket(ws)
    ws.bd(REPO, "close", closed)
    _state(
        ws,
        reviews={
            f"{REPO}:{r1}": t,
            f"{REPO}:{r2}": t,
            f"{REPO}:{closed}": lonely,
            f"other:{r1}": lonely,
        },
    )
    out = ws.orch("status")
    assert "   In review:" in out.splitlines()
    assert f"     {t} → review {r1}, {r2}" in out.splitlines()
    assert f"     {lonely} → review ?" in out.splitlines()


def test_ready_to_merge(workspace):
    ws = workspace()
    a = _ticket(ws, "ready-to-merge")
    b = _ticket(ws, "ready-to-merge")
    out = ws.orch("status")
    assert f"   Ready to merge: {a}, {b}" in out.splitlines()


def test_waiting_for_answer(workspace):
    ws = workspace()
    t = _ticket(ws)
    qid = _ticket(ws)
    _question(ws, qid, blocks=t, answerer="human", question="Which?\nsecond line")
    _question(ws, "done-1", blocks=t, answerer="opus", question="x", answer="y")
    _question(ws, "free-1", answerer="opus", question="no block")
    _question(ws, "gone-1", blocks=t, question="x", db="elsewhere")
    out = ws.orch("status")
    assert "   Waiting for an answer:" in out.splitlines()
    assert f"     {t}: {qid} (human) Which?" in out.splitlines()
    assert "done-1" not in out and "free-1" not in out and "gone-1" not in out


def test_question_text_is_one_line(workspace):
    ws = workspace()
    qid = _ticket(ws)
    _question(ws, qid, blocks="t-1\nrm -rf", question="a" * 200 + "\x1b[31m")
    out = ws.orch("status")
    assert f"     t-1: {qid} (?) {'a' * 80}" in out.splitlines()
    assert "rm -rf" not in out


def test_waiting_for_repo(workspace):
    ws = workspace()
    wp = _ticket(ws, "awaiting-repo")
    stray = _ticket(ws, "awaiting-repo")
    _state(ws, wps={wp: {"db": "csaf-pipeline", "epic": "e-1"}})
    out = ws.orch("status")
    assert "   Waiting for a repo:" in out.splitlines()
    assert f"     {wp} → csaf-pipeline" in out.splitlines()
    assert stray not in "".join(x for x in out.splitlines() if "→" in x)


def test_titles_are_one_line(workspace):
    ws = workspace()
    t = _ticket(ws, "needs-human", title="First\nsecond " + "b" * 100)
    out = ws.orch("status")
    assert f"   {t}: First" in out.splitlines()
    assert "second" not in out


def test_nothing_in_flight_and_no_state_write(workspace):
    ws = workspace()
    _ticket(ws)
    f = _state(ws)
    before = f.read_bytes()
    out = ws.orch("status")
    assert not any(h in out for h in HEADERS)
    assert f.read_bytes() == before


def _running(ws, **extra):
    marker = {"db": REPO, "tid": "r1", "pid": 1, "started": "2026-10-17T10:00:00"} | extra
    _state(ws, running=marker)


def test_running_merge_marker(workspace):
    ws = workspace()
    _running(ws, step="merge", merging="t1")
    out = ws.orch("status")
    assert "  running merge r1 since 10:00, merging t1" in out.splitlines()


def test_running_older_marker(workspace):
    ws = workspace()
    _running(ws)
    out = ws.orch("status")
    assert "  running ticket r1 since 10:00" in out.splitlines()


def test_no_running_marker(workspace):
    ws = workspace()
    assert "Jobs: none" in ws.orch("status").splitlines()


NOW = datetime(2026, 10, 17, 12, 0, tzinfo=UTC)


def _row(tid, role=None, labels=(), updated="2026-10-17T10:55:00Z"):
    lbls = ([f"role:{role}"] if role else []) + list(labels)
    return {
        "id": tid,
        "status": "open",
        "issue_type": "task",
        "labels": lbls,
        "updated_at": updated,
        "description": "",
    }


def _lines(ws, ready, opened, s=None, limit=None):
    C.__init__()
    C.load(ws.sys / "orch.toml")
    if limit is not None:
        C.general["wip_limit"] = limit

    class _Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(readmodel, "open_issues", lambda db: opened if db == REPO else [])
        mp.setattr(readmodel, "datetime", _Now)
        mp.setattr("beads_orch.app.loop.order.read_ready", lambda: {REPO: ready})
        mp.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {REPO: ready})
        mp.setattr("beads_orch.app.loop.run.read_ready", lambda: {REPO: ready})
        return status._pipeline_lines(readmodel.build(s or {}, Need.FLOW))


def _flow_rows():
    reviews = [
        _row("r1", "review", updated="2026-10-17T10:55:00Z"),
        _row("r2", "review", updated="2026-10-17T11:30:00Z"),
    ]
    news = [
        _row("n1", "impl-complex", updated="2026-10-15T07:30:00Z"),
        _row("n2", "impl-complex", updated="2026-10-17T11:00:00Z"),
        _row("n3", "impl-complex", updated="not a time"),
    ]
    waiting = [_row(f"w{i}", labels=["awaiting-review"]) for i in range(3)]
    return reviews + news, reviews + news + waiting


def test_pipeline_summary(workspace):
    ws = workspace()
    ready, opened = _flow_rows()
    lines = _lines(ws, ready, opened, limit=2)
    assert lines == [
        "Pipeline: review 2 (oldest 1h05m), rework 0, in flight 0, new 3 (oldest 2d4h)",
        "in review 3, queued for merge 0, new running 0, limit 2: new work held",
    ]


def test_wip_not_held_without_new_work_or_below_limit(workspace):
    ws = workspace()
    ready, opened = _flow_rows()
    lines = _lines(ws, ready[:2], opened, limit=2)
    assert lines[1] == "in review 3, queued for merge 0, new running 0, limit 2"
    lines = _lines(ws, ready, opened, limit=4)
    assert lines[1] == "in review 3, queued for merge 0, new running 0, limit 4"


def test_wip_expedited_new_work_is_not_held(workspace):
    ws = workspace()
    ready, opened = _flow_rows()
    mark = {"db": REPO, "kind": "ticket", "id": "n", "since": "x"}
    s = {"expedited": [mark | {"id": i} for i in ("n1", "n2", "n3")]}
    lines = _lines(ws, ready, opened, s, limit=2)
    assert lines[1] == "in review 3, queued for merge 0, new running 0, limit 2"
    assert lines[2] == "Expedited: n1 (1 open), n2 (1 open), n3 (1 open)"


def test_wip_no_limit(workspace):
    ws = workspace()
    ready, opened = _flow_rows()
    assert _lines(ws, ready, opened, limit=0)[1] == (
        "in review 3, queued for merge 0, new running 0 (no limit)"
    )


def test_wip_held_by_running_new_work(workspace):
    ws = workspace()
    ready, opened = _flow_rows()
    opened = [x for x in opened if not x["id"].startswith("w")]
    opened.append(_row("w0", labels=["ready-to-merge"]))
    s = {"runs": {"1-1": {"kind": "ticket", "db": REPO, "tid": "n1", "new": True}}}
    lines = _lines(ws, ready, opened, s, limit=2)
    assert lines[1] == "in review 0, queued for merge 1, new running 1, limit 2: new work held"


def test_req576_status_merging_ticket_not_counted(workspace):
    ws = workspace()
    ready, opened = _flow_rows()
    opened = [x for x in opened if not x["id"].startswith("w")]
    opened += [_row("w0", labels=["awaiting-review"]), _row("m1", labels=["ready-to-merge"])]
    s = {"runs": {"1-8": {"kind": "merge", "db": REPO, "merging": "m1"}}}
    lines = _lines(ws, ready, opened, s, limit=2)
    assert (
        lines[1]
        == "in review 1, queued for merge 0 (+1 merging, not counted), new running 0, limit 2"
    )
    opened.append(_row("q1", labels=["ready-to-merge"]))
    lines = _lines(ws, ready, opened, s, limit=2)
    assert (
        lines[1]
        == "in review 1, queued for merge 1 (+1 merging, not counted), new running 0, limit 2: new work held"
    )


def test_req576_status_command_merging_ticket_not_counted(workspace):
    ws = workspace()
    _ticket(ws, "awaiting-review")
    m1 = _ticket(ws, "ready-to-merge")
    f = _state(ws, runs={"1-8": {"kind": "merge", "db": REPO, "merging": m1}})
    before = f.read_bytes()
    lines = ws.orch("status").splitlines()
    assert (
        "in review 1, queued for merge 0 (+1 merging, not counted), new running 0, limit 2" in lines
    )
    assert not any("new work held" in line for line in lines)
    assert f.read_bytes() == before


def test_only_waiting_leaves_pipeline_counts_at_zero(workspace):
    ws = workspace()
    _, opened = _flow_rows()
    waiting = [x for x in opened if x["id"].startswith("w")]
    lines = _lines(ws, [], waiting, limit=2)
    assert lines == [
        "Pipeline: review 0, rework 0, in flight 0, new 0",
        "in review 3, queued for merge 0, new running 0, limit 2",
    ]


def test_nothing_to_report_prints_nothing(workspace):
    ws = workspace()
    assert _lines(ws, [], []) == []


@pytest.mark.req("REQ-370")
@pytest.mark.parametrize("names", [("y", "z"), ()], ids=["Two changes in flight", "None in flight"])
def test_req370_changes_in_flight(workspace, monkeypatch, tmp_path, names):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            f"[repos.{REPO}]", f"[repos.{REPO}]\nintegration_branches = true"
        )
        + f'\n[repos.{REPO}.pipeline]\nsteps = ["propose", "plan"]\n'
        + 'propose_role = "impl-complex"\nmax_changes = 2\n',
        encoding="utf-8",
    )
    items = [
        {
            "name": name,
            "key": f"{REPO}:openspec/changes/{name}",
            "change_ticket": f"c-{name}",
            "plan": f"p-{name}",
            "run": "123456789abc",
        }
        for name in names
    ]
    f = _state(ws, pipeline={REPO: {"v": 1, "in_flight": items}})
    before = f.read_bytes()
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    expected = f"Changes in flight: {REPO} 2/2 (y, z)"
    for with_stage in (False, True):
        if with_stage:
            _ticket(ws, "role:impl-complex")
        lines = ws.orch("status").splitlines()
        if names:
            assert expected in lines
            if with_stage:
                stage = next(i for i, line in enumerate(lines) if line.startswith("Pipeline:"))
                assert lines[stage + 1] == expected
        else:
            assert not any(line.startswith("Changes in flight:") for line in lines)
        assert f.read_bytes() == before
    calls = [json.loads(x)["argv"] for x in log.read_text().splitlines()]
    assert not [call for call in calls if call[0] == "show"]


def test_one_expedited_change(workspace):
    ws = workspace()
    opened = [_row(f"x.{i}", "impl-complex") for i in range(4)] + [_row("y.1", "impl-complex")]
    key = f"{REPO}:openspec/changes/x"
    s = {
        "specs": {key: {"tickets": {f"x.{i}": {} for i in range(4)}}},
        "expedited": [{"db": REPO, "kind": "change", "id": "x", "since": "t"}, "junk"],
    }
    lines = _lines(ws, [], opened, s)
    assert lines == ["Expedited: x (4 open)", "expedite reorders only; other work still starts"]


def test_no_marks_no_expedite_note(workspace):
    ws = workspace()
    lines = _lines(ws, [], [_row("x.1", "impl-complex")], {})
    assert not any("expedite" in x.lower() for x in lines)


def test_status_prints_the_expedited_line(workspace):
    ws = workspace()
    a = _ticket(ws, "role:impl-complex")
    _state(ws, expedited=[{"db": REPO, "kind": "ticket", "id": a, "since": "t"}])
    out = ws.orch("status").splitlines()
    assert f"Expedited: {a} (1 open)" in out
    assert out.index(f"Expedited: {a} (1 open)") < out.index("Open questions for you: 0")


def test_malformed_expedited_state_is_survived(workspace, monkeypatch, tmp_path):
    ws = workspace()
    log = tmp_path / "bd.log"
    _ticket(ws, "role:impl-complex")
    f = _state(ws, expedited="x")
    before = f.read_bytes()
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    out = ws.orch("status")
    assert "Traceback" not in out and "Expedited:" not in out
    assert "Pipeline: review 0, rework 0, in flight 0, new 1 (oldest" in out
    assert f.read_bytes() == before
    assert log.exists()
    verbs = {json.loads(x)["argv"][0] for x in log.read_text().splitlines()}
    assert verbs and verbs <= {"list", "ready", "show"}


@pytest.mark.parametrize("shape", ["legacy", "runs", "mixed"])
def test_running_ticket_is_not_listed_as_orphaned(workspace, shape):
    ws = workspace()
    t = _ticket(ws, "role:impl-simple")
    r = _ticket(ws, "role:impl-simple")
    u = _ticket(ws, "role:impl-simple")
    for x in (t, r, u):
        ws.bd(REPO, "update", x, "--status", "in_progress")
    marker = {"db": REPO, "tid": t, "pid": 1, "started": "2026-10-17T10:00:00"}
    run = {"kind": "ticket", "db": REPO, "tid": r, "started": "2026-10-17T10:05:00"}
    if shape == "legacy":
        _state(ws, running=marker)
        shown = [t]
    elif shape == "runs":
        _state(ws, runs={"1-1": run})
        shown = [r]
    else:
        _state(ws, running=marker, runs={"1-1": run})
        shown = [t, r]
    out = ws.orch("status")
    lines = out.splitlines()
    for x in shown:
        assert any(f"ticket {x} " in ln and "since 10:" in ln for ln in lines)
        assert f"   {x} ({REPO})" not in lines
    assert "Possibly orphaned in_progress:" in lines
    assert f"   {u} ({REPO})" in lines


def test_status_reads_labels_from_list_rows(workspace, monkeypatch, tmp_path):
    ws = workspace()
    log = tmp_path / "bd.log"
    _ticket(ws)
    _ticket(ws, "awaiting-review")
    _ticket(ws, "ready-to-merge")
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    out = ws.orch("status")
    assert "1 ready to merge" in out
    calls = [json.loads(x)["argv"] for x in log.read_text().splitlines()]
    assert not [c for c in calls if c[0] == "show"]
    full = [c for c in calls if c[:3] == ["list", "--limit", "0"]]
    assert len(full) == len(C.load(ws.sys / "orch.toml").repos)
