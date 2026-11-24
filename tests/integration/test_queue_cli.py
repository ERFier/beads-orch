"""orch queue (ADR-0057 Decision 8): the dispatch order and the waiting reasons, read-only."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.adapters import notify as notify_module
from beads_orch.app.cli import main
from beads_orch.app.cli import parser as app_cli_parser
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import order
from beads_orch.app.loop import order as app_loop_order
from beads_orch.platform import hooks
from beads_orch.platform.config import C, key
from beads_orch.store.state import load_state
from tests.loop_modules import patch_loop

pytestmark = pytest.mark.component("ops")

REPO = "csaf-toolkit"
READ_ONLY = {"list", "ready", "show", "memories", "comments"}


@pytest.fixture
def ws(workspace, monkeypatch, tmp_path):
    # cli.main in-process loads the spy plugin; keep its hooks out of other tests' process
    fresh: dict = {}
    monkeypatch.setattr(hooks, "HOOKS", fresh)
    monkeypatch.setattr(notify_module, "HOOKS", fresh)
    monkeypatch.setattr(hooks, "_loaded", False)
    w = workspace(plugin_files=["plugins/spy.py"])
    (w.sys / "plugins").mkdir()
    (w.sys / "plugins" / "spy.py").write_text(
        "from beads_orch.platform.hooks import EVENTS, on\n\n"
        "for _e in EVENTS:\n"
        f"    on(_e)(lambda **kw: open({str(tmp_path / 'hook-ran')!r}, 'a').write('x'))\n"
    )
    w.log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(w.log))
    w.spy = tmp_path / "hook-ran"
    return w


def mk(ws, role="impl-simple", *labels, repo=REPO):
    lbls = ",".join(([f"role:{role}"] if role else []) + list(labels))
    return ws.bd(repo, "create", "T", "-t", "task", "-l", lbls, "-p", "1")["id"]


def state_file(ws):
    return ws.sys / ".orchestra" / "state.json"


def seed(ws, **fields):
    state_file(ws).parent.mkdir(exist_ok=True)
    state_file(ws).write_text(json.dumps(fields))


def queue(ws, *args):
    """The output without the plugin-load log line of the spy plugin."""
    out = ws.orch("queue", "--repo", REPO, *args)
    return "".join(x for x in out.splitlines(keepends=True) if not x.startswith("[orch "))


def doc_of(ws, *args):
    """The document of `orch queue --json`."""
    return json.loads(queue(ws, *args, "--json"))


def ordered(ws):
    doc = doc_of(ws)
    return [n["id"] for n in doc["repos"][0]["next"]]


def test_req300_queue_order(ws):
    plain = mk(ws)
    marked = mk(ws)
    redo = mk(ws)
    agentless = mk(ws, "spec-archive")
    seed(
        ws,
        expedited=[{"db": REPO, "kind": "ticket", "id": marked, "since": "2026-10-28"}],
        tickets={f"{REPO}:{redo}": {"attempts": 1}},
    )
    out = queue(ws)
    lines = [x for x in out.splitlines() if x[:1].isdigit()]
    assert lines[0] == f"1. {marked} impl-simple qwen: expedited {marked}, stage new, bd ready #2"
    assert lines[1] == f"2. {redo} impl-simple qwen: stage rework, bd ready #3"
    assert lines[2:] == [
        f"3. {plain} impl-simple qwen: stage new, bd ready #1",
        f"4. {agentless} spec-archive -: stage new, bd ready #4",
    ]


def test_req300_queue_matches_loop(ws, monkeypatch):
    ids = [mk(ws) for _ in range(3)] + [mk(ws, "review")]
    seed(
        ws,
        expedited=[{"db": REPO, "kind": "ticket", "id": ids[2], "since": "2026-10-28"}],
        tickets={f"{REPO}:{ids[1]}": {"sendbacks": 1}},
    )
    printed = ordered(ws)
    monkeypatch.chdir(ws.sys)
    C.load(ws.sys / "orch.toml")
    s = load_state()
    rows = {REPO: app_loop_order.ready(REPO)}
    picks = []
    while True:
        db, i, _role = order.next_ticket(s=s, ready_by_db=rows, open_by_db={})
        if not i:
            break
        picks.append(i["id"])
        rows[db] = [r for r in rows[db] if r["id"] != i["id"]]
    assert printed == picks and len(picks) == 4


def test_req300_queue_header(ws, monkeypatch, tmp_path):
    t = mk(ws)
    until = datetime.now(UTC) + timedelta(hours=2)
    seed(
        ws,
        dispatch_pause={
            "by": "alice",
            "since": "2026-10-28T08:00:00Z",
            "until": until.isoformat(),
            "reason": "",
        },
    )
    out = queue(ws).splitlines()
    pause = f"dispatch paused by alice until {until.astimezone():%H:%M}: nothing starts"
    assert out[0] == pause
    assert out.index(pause) < next(i for i, x in enumerate(out) if x.startswith("1. "))
    assert t in out[2]
    seed(ws)
    machine = tmp_path / "machine.toml"
    machine.write_text(
        '[schedule]\ndefault_profile = "all"\n\n[profiles.all]\nhold = ["tickets"]\n'
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    out = queue(ws)
    assert out.splitlines()[0] == "tickets held by schedule: nothing starts"
    assert doc_of(ws)["held"] == {"schedule": "tickets"}


def test_req300_queue_read_only(ws):
    mk(ws)
    waiting = mk(ws, None)
    seed(ws, expedited=[])
    qdir = ws.sys / ".orchestra" / "questions"
    qdir.mkdir()
    (qdir / f"{REPO}__q1.json").write_text(
        json.dumps({"id": "q1", "db": REPO, "blocks": waiting, "answerer": "human"})
    )
    (ws.sys / ".orchestra" / "orch.lock").write_text("held by another process")
    watched = [*ws.sys.glob(".orchestra/**/*")]
    before = {p: p.read_bytes() for p in watched if p.is_file()}
    ws.log.unlink(missing_ok=True)
    out = ws.orch("queue", "--all")
    assert "1. " in out
    assert {p: p.read_bytes() for p in watched if p.is_file()} == before
    assert sorted(ws.sys.glob(".orchestra/**/*")) == sorted(watched)
    verbs = {json.loads(x)["argv"][0] for x in ws.log.read_text().splitlines()}
    assert verbs and verbs <= READ_ONLY
    assert not ws.spy.exists()


def run_with_skips(ws, monkeypatch, capsys, skips, *args):
    """cli.main with the dispatch filter reporting `skips` for the ticket ids it names."""

    def fake(*a, skipped=None, **kw):
        skipped.extend(skips)
        return []

    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr(order, "dispatchable", fake)
    main.main(["queue", "--repo", REPO, *args])
    return capsys.readouterr().out


def test_req301_queue_json(ws, monkeypatch, capsys):
    t = mk(ws)
    out = run_with_skips(
        ws, monkeypatch, capsys, [(t, "change-held", "x:\x1b[31m conflict")], "--all", "--json"
    )
    assert "\x1b" not in out and "\\u001b" in out
    doc = json.loads(next(x for x in out.splitlines() if x[:1] == "{"))
    assert doc["v"] == 1 and doc["held"] is None
    (row,) = doc["repos"][0]["waiting"]
    assert (row["id"], row["reason"], row["detail"]) == (t, "change-held", "x:\x1b[31m conflict")


def test_req301_queue_text_cleans_and_keeps_long_lists(ws, monkeypatch, capsys):
    t = mk(ws)
    kids = [f"{REPO}-{'k' * 30}.{n}" for n in range(20)]
    out = run_with_skips(ws, monkeypatch, capsys, [(t, "sub-tickets", ", ".join(kids))], "--all")
    assert ", ".join(kids) in out
    out = run_with_skips(ws, monkeypatch, capsys, [(t, "change-held", "a\x1b[2Jb")], "--all")
    assert "\x1b" not in out and "change held: a?[2Jb" in out


@pytest.mark.parametrize(
    "reason,expect",
    [
        ("label", "held by label: awaiting-review"),
        ("wip", "3 in review, 0 queued for merge, 0 new running, wip_limit 2"),
        ("blocked", "blocked by {blocker}"),
        ("question", "waiting for an answer q20 (human)"),
        ("in-progress", "in progress (job 1-7)"),
        ("not-ready", "not ready in Beads"),
        ("ancestor-running", "waiting for the running job of: {blocker}"),
    ],
)
def test_req301_queue_all_reasons(ws, reason, expect):
    blocker = mk(ws, None)
    extra: list[str] = []
    state: dict = {}
    if reason == "label":
        extra = ["awaiting-review"]
    t = mk(ws, "impl-simple", *extra)
    if reason == "ancestor-running":
        ws.bd(REPO, "update", blocker, "--status", "in_progress")
        t = ws.bd(REPO, "create", "T", "-t", "task", "-l", "role:impl-simple", "--parent", blocker)[
            "id"
        ]
        state = {"runs": {"1-7": {"kind": "ticket", "tid": blocker, "db": REPO}}}
    if reason == "wip":
        for _ in range(3):
            mk(ws, None, "awaiting-review")
    if reason == "blocked":
        ws.bd(REPO, "dep", "add", t, blocker)
    if reason == "question":
        ws.bd(REPO, "update", t, "--status", "blocked")
        qdir = ws.sys / ".orchestra" / "questions"
        qdir.mkdir(parents=True)
        (qdir / f"{REPO}__q20.json").write_text(
            json.dumps({"id": "q20", "db": REPO, "blocks": t, "answerer": "human"})
        )
    if reason == "in-progress":
        ws.bd(REPO, "update", t, "--status", "in_progress")
        state = {"runs": {"1-7": {"tid": t, "db": REPO}}}
    if reason == "not-ready":
        ws.bd(REPO, "update", t, "--status", "blocked")
    seed(ws, **state)
    out = queue(ws, "--all")
    assert f"{t} impl-simple: {expect.format(blocker=blocker)}" in out
    if reason == "wip":
        assert not any(x[:1].isdigit() for x in out.splitlines())


def test_req301_queue_ancestor_running_json(ws):
    parent = mk(ws, None)
    ws.bd(REPO, "update", parent, "--status", "in_progress")
    child = ws.bd(REPO, "create", "T", "-t", "task", "-l", "role:impl-simple", "--parent", parent)[
        "id"
    ]
    seed(ws, runs={"1-7": {"kind": "ticket", "tid": parent, "db": REPO}})
    doc = doc_of(ws, "--all")["repos"][0]
    assert doc["next"] == []
    (row,) = doc["waiting"]
    assert (row["id"], row["reason"], row["detail"]) == (child, "ancestor-running", parent)


def test_req301_queue_provider_paused(ws):
    t = mk(ws)
    until = datetime.now(UTC) + timedelta(hours=3)
    seed(ws, paused={"qwen": {"cls": "manual", "until": until.isoformat(), "detail": ""}})
    out = queue(ws, "--all")
    assert f"{t} impl-simple: provider paused: qwen until {until.astimezone():%H:%M}" in out
    waiting = doc_of(ws, "--all")["repos"][0]["waiting"]
    assert [w["reason"] for w in waiting] == ["provider-paused"]


def test_queue_unknown_repo_exits_2(ws):
    out = ws.orch("queue", "--repo", "nope", check=False)
    assert "unknown repo 'nope'" in out and REPO in out
    assert "csaf-toolkit" in out and "sys" in out


def test_req300_queue_leaves_pool_and_memos_alone(ws, monkeypatch, capsys):
    """Threat-model RV8/RV9: in-process, no memo moves, pool.json is untouched, bd only reads."""
    from beads_orch.app.cli.common import REFUSED_IN_AGENT_RUN

    assert "queue" not in REFUSED_IN_AGENT_RUN
    for _ in range(3):
        mk(ws, None, "awaiting-review")
    mk(ws)
    mk(ws, None)
    seed(ws, expedited=[])
    pool = ws.sys / ".orchestra" / "pool.json"
    pool.write_text('[{"label": "x", "work": "gate", "reason": "r"}]')
    before = {p: p.read_bytes() for p in ws.sys.glob(".orchestra/**/*") if p.is_file()}
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr(order, "_WIP", ("keep",))
    for name in ("_HELD", "_CHANGE_HELD", "_WAITING"):
        patch_loop(monkeypatch, name, {("a", "b"): "memo"} if name != "_WAITING" else {})
    memos = (order._WIP, dict(loop._HELD), dict(loop._CHANGE_HELD), dict(loop._WAITING))
    ws.log.unlink(missing_ok=True)
    main.main(["queue", "--all"])
    capsys.readouterr()
    assert (order._WIP, loop._HELD, loop._CHANGE_HELD, loop._WAITING) == memos
    assert {p: p.read_bytes() for p in ws.sys.glob(".orchestra/**/*") if p.is_file()} == before
    verbs = {json.loads(x)["argv"][0] for x in ws.log.read_text().splitlines()}
    assert verbs and verbs <= READ_ONLY


def test_req301_queue_hostile_values_stay_one_printable_line(ws, monkeypatch, capsys):
    t = mk(ws)
    hostile = "a\x1b[31m‮\r\nb c\x00"
    skips = [(t, "change-held", hostile)]
    text = run_with_skips(ws, monkeypatch, capsys, skips, "--all")
    assert "\x1b" not in text and "‮" not in text and " " not in text
    assert "\r" not in text and "\x00" not in text
    assert "change held: a?[31m?" in text
    text = run_with_skips(
        ws, monkeypatch, capsys, [(t, "sub-tickets", f"k\x1b[2J, {hostile}")], "--all"
    )
    assert not any(c in text for c in "\x1b‮ \r\x00")
    js = run_with_skips(ws, monkeypatch, capsys, skips, "--all", "--json")
    assert all(ord(c) < 0x7F and (c >= " " or c == "\n") for c in js)
    assert json.loads(js.splitlines()[-1])["repos"][0]["waiting"][0]["detail"] == hostile


def test_req301_queue_hostile_question_and_json_stay_escaped(ws):
    t = mk(ws)
    ws.bd(REPO, "update", t, "--status", "blocked")
    qdir = ws.sys / ".orchestra" / "questions"
    qdir.mkdir(parents=True)
    (qdir / f"{REPO}__q1.json").write_text(
        json.dumps({"id": "q\x1b[31m1", "db": REPO, "blocks": t, "answerer": "hu‮man\r"})
    )
    out = queue(ws, "--all")
    assert not any(c in out for c in "\x1b‮\r")
    assert f"{t} impl-simple: waiting for an answer q?[31m1 (hu?man" in out
    raw = queue(ws, "--all", "--json")
    assert all(ord(c) < 0x7F and (c >= " " or c == "\n") for c in raw)
    assert "\\u001b" in raw and "\\u202e" in raw


def _wip_setup(ws, running_new):
    for _ in range(1):
        mk(ws, None, "awaiting-review")
    t = mk(ws)
    runs = {}
    if running_new:
        r = mk(ws, None)
        runs = {"1-9": {"kind": "ticket", "tid": r, "db": REPO, "new": True}}
    seed(ws, runs=runs)
    return t


@pytest.mark.req("REQ-549")
def test_req549_queue_held_by_running_new_work(ws):
    t = _wip_setup(ws, True)
    assert f"{t} impl-simple: 1 in review, 0 queued for merge, 1 new running, wip_limit 2" in queue(
        ws, "--all"
    )
    (row,) = doc_of(ws, "--all")["repos"][0]["waiting"]
    assert (row["id"], row["reason"], row["detail"]) == (
        t,
        "wip",
        "1 in review, 0 queued for merge, 1 new running, wip_limit 2",
    )


@pytest.mark.req("REQ-549")
@pytest.mark.parametrize("running_new", [True, False], ids=["held", "not held"])
def test_req549_queue_same_count_as_the_loop(ws, monkeypatch, running_new):
    t = _wip_setup(ws, running_new)
    before = state_file(ws).read_bytes()
    doc = doc_of(ws, "--all")
    assert state_file(ws).read_bytes() == before
    held = [w["id"] for w in doc["repos"][0]["waiting"] if w["reason"] == "wip"]
    monkeypatch.chdir(ws.sys)
    C.load(ws.sys / "orch.toml")
    s = load_state()
    rows = {REPO: app_loop_order.ready(REPO)}
    opened = {REPO: app_cli_parser.open_issues(REPO)}
    picked = [
        c.issue["id"]
        for _db, c in order.dispatch_order(frozenset(), {}, s, rows, open_by_db=opened, quiet=True)
    ]
    assert (t in held) == (t not in picked) == running_new


@pytest.mark.req("REQ-549")
def test_req549_merging_ticket_named_apart(ws):
    mk(ws, None, "awaiting-review")
    u = mk(ws, None, "ready-to-merge")
    t = mk(ws)
    seed(ws, runs={"1-7": {"kind": "merge", "db": REPO, "merging": u}})
    held = [w for w in doc_of(ws, "--all")["repos"][0]["waiting"] if w["id"] == t]
    assert not [w for w in held if w["reason"] == "wip"]
    mk(ws, None, "ready-to-merge")
    (row,) = [w for w in doc_of(ws, "--all")["repos"][0]["waiting"] if w["id"] == t]
    assert (row["reason"], row["detail"]) == (
        "wip",
        "1 in review, 1 queued for merge (+1 merging, not counted), 0 new running, wip_limit 2",
    )


@pytest.mark.req("REQ-573")
def test_req573_members_in_the_queue(ws):
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            f"[repos.{REPO}]", f"[repos.{REPO}]\nintegration_branches = true"
        )
        + f'\n[repos.{REPO}.pipeline]\nsteps = ["propose", "plan"]\n'
        + 'propose_role = "impl-complex"\nmax_changes = 1\n',
        encoding="utf-8",
    )
    t = mk(ws)
    seed(
        ws,
        pipeline={
            REPO: {
                "v": 1,
                "in_flight": [
                    {
                        "name": "y",
                        "key": f"{REPO}:openspec/changes/y",
                        "change_ticket": None,
                        "plan": "x-1",
                        "run": "a" * 12,
                    }
                ],
            }
        },
        specs={
            f"{REPO}:bug-batch/gate-bugs": {
                "format": "bugs",
                "integration": True,
                "epic": "zz-1",
                "tickets": {t: []},
                "slot": "waiting",
                "slot_since": "2026-11-01T10:00:00Z",
            }
        },
    )
    before = state_file(ws).read_bytes()
    assert f"{t} impl-simple: waiting for a change slot: 1 of 1" in queue(ws, "--all")
    (row,) = doc_of(ws, "--all")["repos"][0]["waiting"]
    assert (row["id"], row["reason"], row["detail"]) == (
        t,
        "change-slot",
        "waiting for a change slot: 1 of 1",
    )
    assert state_file(ws).read_bytes() == before


def test_req301_queue_plan_running_json_and_text(ws):
    """A ticket below a running plan's run ticket waits as `plan-running`, detail the run id."""
    run = mk(ws, None)
    ws.bd(REPO, "update", run, "--status", "in_progress")
    child = ws.bd(REPO, "create", "T", "-t", "task", "-l", "role:impl-simple", "--parent", run)[
        "id"
    ]
    hold = {"db": REPO, "tid": run, "since": "2020-01-01T00:00:00Z", "anchors": [run]}
    seed(ws, plan_holds={key(REPO, run): hold})
    (row,) = doc_of(ws, "--all")["repos"][0]["waiting"]
    assert (row["id"], row["reason"], row["detail"]) == (child, "plan-running", run)
    assert f"{child} impl-simple: created by the running plan or replan: {run}" in queue(
        ws, "--all"
    )
