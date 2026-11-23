"""Human decision commands against temporary repositories and offline Beads fakes."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from beads_orch.app import decisions as app_decisions
from beads_orch.app.cli import parser
from beads_orch.core import decisions as core_decisions
from beads_orch.platform.config import C
from beads_orch.platform.util import git
from beads_orch.store import decisions

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"


def run(ws, action, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "decisions", action, "--repo", DB, *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        timeout=60,
    )


def state(ws):
    path = ws.sys / ".orchestra" / "state.json"
    return json.loads(path.read_text()) if path.exists() else {}


def reg(ws):
    return decisions.registry(state(ws), DB)


@pytest.mark.parametrize(
    "case",
    ["log", "second", "folder", "selection", "unknown", "failure", "interrupt", "invalid-date"],
)
def test_req364_import(workspace, monkeypatch, capsys, case):
    ws = workspace()
    log = ws.sys / "decisions.md"
    log.write_text(
        "- 2026-10-12 [ADR-0014] Single-repo mode\n- 2026-10-20 Answers are in English\n"
    )
    if case == "invalid-date":
        log.write_text("- 2026-02-30 [ADR-0014] Valid text\n")
        result = run(ws, "import", str(log))
        assert result.returncode == 0, result.stderr
        assert len(reg(ws)) == 1
        assert next(iter(reg(ws).values()))["date"] == decisions._today()
        result = run(ws, "import", str(log))
        assert result.returncode == 0, result.stderr
        assert len(reg(ws)) == 1
        assert len([r for r in ws.issues(DB).values() if r.get("issue_type") == "decision"]) == 1
        return
    if case in ("failure", "interrupt"):
        C.load(ws.sys / "orch.toml")
        original = app_decisions.beads.bd_create
        count = 0

        def fail_second(*args, **kw):
            nonlocal count
            count += 1
            if count == 2:
                if case == "interrupt":
                    raise KeyboardInterrupt
                raise RuntimeError("bd create failed")
            return original(*args, **kw)

        monkeypatch.setattr("beads_orch.adapters.beads.bd.bd_create", fail_second)
        args = parser.build_parser().parse_args(["decisions", "import", "--repo", DB, str(log)])
        if case == "interrupt":
            with pytest.raises(KeyboardInterrupt):
                args.f(args)
        else:
            assert args.f(args) == 1
        second = app_decisions.entries(log)[1].key
        if case == "failure":
            assert second in capsys.readouterr().err
        assert len(reg(ws)) == 1
        monkeypatch.setattr("beads_orch.adapters.beads.bd.bd_create", original)
        result = run(ws, "import", str(log))
        assert result.returncode == 0, result.stderr
        assert len(reg(ws)) == 2
        return
    if case in ("selection", "unknown"):
        with log.open("a") as file:
            file.write("- [ADR-0015] Strategies\n")
        result = run(ws, "import", str(log), "--dry-run")
        assert result.returncode == 0, result.stderr
        assert not (ws.sys / ".orchestra" / "state.json").exists()
        for e in app_decisions.entries(log):
            assert f"{e.key}  {e.date}  {e.text[:80]}" in result.stdout
        assert not [r for r in ws.issues(DB).values() if r.get("issue_type") == "decision"]
        key = "ADR-0015" if case == "selection" else "ADR-0099"
        result = run(ws, "import", str(log), "--only", key)
        assert result.returncode == (0 if case == "selection" else 2), result.stderr
        if case == "unknown":
            assert key in result.stderr
            assert not reg(ws)
        else:
            assert [e["source"] for e in reg(ws).values()] == ["import:ADR-0015"]
        return
    result = run(ws, "import", str(log))
    assert result.returncode == 0, result.stderr
    before = reg(ws)
    assert len(before) == 2
    assert {e["source"] for e in before.values()} == {
        f"import:{e.key}" for e in app_decisions.entries(log)
    }
    assert {e["adr"] for e in before.values()} == {"ADR-0014", None}
    rows = ws.issues(DB)
    for rid, entry in before.items():
        row = rows[rid]
        assert row["issue_type"] == "decision" and row["status"] == "closed"
        assert row["priority"] == 4 and row["labels"] == ["decision"]
        assert entry["scope"] == "base" and entry["areas"] == []
        assert entry["superseded_by"] is None
        assert entry["sha"] == core_decisions.digest(row["title"], row["description"])
        assert f"from {log}" in row["description"]
    if case == "second":
        result = run(ws, "import", str(log))
        assert result.returncode == 0
        assert reg(ws) == before
        for e in app_decisions.entries(log):
            assert f"{e.key} already registered" in result.stdout
        result = run(ws, "import", str(log), "--dry-run")
        assert result.stdout.count("(registered)") == 2
    elif case == "folder":
        folder = ws.root / DB / "docs" / "adr"
        folder.mkdir(parents=True)
        (folder / "0014-single.md").write_text("# Single-repo mode\n")
        (folder / "0015-strategies.md").write_text("# Strategies\n")
        git("add", ".", cwd=ws.root / DB)
        git("commit", "-qm", "ADR fixtures", cwd=ws.root / DB)
        day = git("log", "-1", "--format=%cs", cwd=ws.root / DB).stdout.strip()
        result = run(ws, "import", str(folder))
        assert result.returncode == 0, result.stderr
        added = set(reg(ws)) - set(before)
        assert len(added) == 1
        rid = added.pop()
        assert reg(ws)[rid]["adr"] == "ADR-0015"
        assert reg(ws)[rid]["date"] == day
        assert ws.issues(DB)[rid]["title"].startswith("Strategies")
        assert (
            f"Strategies see {folder / '0015-strategies.md'}" in ws.issues(DB)[rid]["description"]
        )


@pytest.mark.parametrize("case", ["list", "lost", "task", "retired"])
def test_req365_list_accept(workspace, case):
    ws = workspace()
    ids = []
    for title, typ in (("First", "decision"), ("Second", "decision"), ("Task", "task")):
        ids.append(ws.bd(DB, "create", title, "-t", typ, "-l", "decision")["id"])
    if case == "task":
        result = run(ws, "accept", ids[0], ids[2])
        assert result.returncode == 2
        assert ids[2] in result.stderr
        assert not reg(ws)
        return
    result = run(ws, "accept", *ids[:2])
    assert result.returncode == 0, result.stderr
    assert set(reg(ws)) == set(ids[:2])
    if case == "lost":
        (ws.sys / ".orchestra" / "state.json").write_text("{}")
        ws.bd(DB, "update", ids[0], "--title", "Current text")
        result = run(ws, "accept", ids[0])
        assert result.returncode == 0, result.stderr
        entry = reg(ws)[ids[0]]
        row = ws.issues(DB)[ids[0]]
        assert entry["sha"] == core_decisions.digest(row["title"], row["description"])
        assert entry["source"] == "accept" and entry["scope"] == "base"
        assert app_decisions.select(reg(ws), ws.issues(DB), areas=set(), change=None, db=DB)
    elif case == "retired":
        result = run(ws, "retire", ids[0], "--reason", "Old rule")
        assert result.returncode == 0, result.stderr
        result = run(ws, "list")
        assert "  retired  First" in result.stdout
        assert "  ok  Second" in result.stdout
    else:
        ws.bd(DB, "update", ids[1], "--title", "Changed\nSecond")
        result = run(ws, "list")
        assert result.returncode == 0, result.stderr
        lines = [line for line in result.stdout.splitlines() if not line.startswith("[orch ")]
        assert len(lines) == 2
        for rid, title, status in zip(
            ids[:2], ("First", "Changed Second"), ("ok", "changed"), strict=True
        ):
            e = reg(ws)[rid]
            assert f"{rid}  {e['date']}  -  base  {status}  {title}" in result.stdout


def _accepted(ws, n=2):
    ids = [
        ws.bd(DB, "create", f"Rule {i}", "-t", "decision", "-l", "decision")["id"] for i in range(n)
    ]
    result = run(ws, "accept", *ids)
    assert result.returncode == 0, result.stderr
    return ids


def _bd_calls(log):
    return log.read_text() if log.exists() else ""


@pytest.mark.parametrize(
    "case",
    [
        "plain",
        "by",
        "unregistered",
        "already",
        "repeated",
        "by-unregistered",
        "by-superseded",
        "by-among",
        "empty",
        "missing",
    ],
)
def test_req371_retire(workspace, monkeypatch, tmp_path, case):
    ws = workspace()
    a, b = _accepted(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    if case == "already":
        assert run(ws, "retire", a, "--reason", "first").returncode == 0
    elif case == "missing":
        ws.bd(DB, "label", "remove", a, "decision")
    before_state = (ws.sys / ".orchestra" / "state.json").read_text()
    log.unlink(missing_ok=True)
    bad = {
        "unregistered": (["no-such-1"], []),
        "already": ([a], []),
        "repeated": ([b, b], []),
        "by-unregistered": ([a], ["--by", "no-such-1"]),
        "by-among": ([a, b], ["--by", b]),
    }
    if case == "by-superseded":
        assert run(ws, "retire", b, "--reason", "first").returncode == 0
        before_state = (ws.sys / ".orchestra" / "state.json").read_text()
        log.unlink(missing_ok=True)
        bad[case] = ([a], ["--by", b])
    if case in bad:
        ids, extra = bad[case]
        result = run(ws, "retire", *ids, *extra, "--reason", "x")
        assert result.returncode == 2
        offender = extra[1] if extra and case.startswith("by") else ids[-1]
        assert f"decisions retire: {offender}: " in result.stderr
        assert (ws.sys / ".orchestra" / "state.json").read_text() == before_state
        assert "comments" not in _bd_calls(log) and '"dep"' not in _bd_calls(log)
        return
    if case == "empty":
        result = run(ws, "retire", a, "--reason", "\x1b \t")
        assert result.returncode == 2
        assert "decisions retire: --reason is empty" in result.stderr
        assert (ws.sys / ".orchestra" / "state.json").read_text() == before_state
        return
    by = ["--by", b] if case == "by" else []
    result = run(ws, "retire", a, *by, "--reason", "Same rule")
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [a]
    assert reg(ws)[a]["retired"]["reason"] == "Same rule"
    lines = run(ws, "list").stdout
    if case == "by":
        assert reg(ws)[a]["superseded_by"] == b
        assert [b, "supersedes"] in ws.issues(DB)[b].get("links", []) or [a, "supersedes"] in (
            ws.issues(DB)[b].get("links", [])
        )
        assert f"superseded by {b}" in lines
    elif case == "missing":
        assert f"{a}  " in lines and "  missing" in lines
    else:
        assert "  retired  Rule 0" in lines
    rows = {r["id"]: r for r in ws.issues(DB).values()}
    sel = app_decisions.select(reg(ws), rows, areas=set(), change=None, db=DB)
    assert not [x for x in sel if f"({a})" in x]


@pytest.mark.parametrize(
    "case", ["reason", "closed", "hostile", "comment-fails", "replacement-removed"]
)
def test_req372_recorded(workspace, monkeypatch, tmp_path, case):
    ws = workspace()
    a, b = _accepted(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    if case == "closed":
        ws.bd(DB, "close", a)
    before = dict(ws.issues(DB)[a])
    digest = reg(ws)[a]["sha"]
    reason = "Same rule"
    by: list[str] = []
    if case in ("reason", "replacement-removed"):
        by = ["--by", b]
    if case == "hostile":
        reason = "-x\x1b$(rm -rf ~)"
    if case == "comment-fails":
        monkeypatch.setenv("FAKE_BD_FAIL", "comments")
    log.unlink(missing_ok=True)
    result = run(ws, "retire", a, *by, f"--reason={reason}")
    assert result.returncode == 0, result.stderr
    entry = reg(ws)[a]
    row = ws.issues(DB)[a]
    if case == "reason":
        assert entry["retired"] == {"date": decisions._today(), "reason": "Same rule"}
        assert (
            row["comments"][-1]["text"] == f"Superseded by {b} (orch decisions retire): Same rule"
        )
    elif case == "closed":
        for key in ("status", "labels", "title", "description"):
            assert row[key] == before[key]
        assert row["status"] == "closed" and entry["sha"] == digest
        for word in ('"close"', '"reopen"', '"label"', '"update"'):
            assert word not in log.read_text()
    elif case == "hostile":
        assert "\x1b" not in entry["retired"]["reason"]
        assert row["comments"][-1]["text"].startswith("Retired (orch decisions retire):")
        calls = [json.loads(x)["argv"] for x in log.read_text().splitlines()]
        assert [c for c in calls if "rm -rf" in " ".join(c)] == [
            c for c in calls if c[:2] == ["comments", "add"]
        ]
        assert all("rm -rf" in c[-1] for c in calls if c[:2] == ["comments", "add"])
    elif case == "comment-fails":
        assert f"decisions retire: {a}: comment not written: " in result.stderr
        assert entry["retired"]["reason"] == "Same rule"
    else:
        assert entry["superseded_by"] == b
        change = "app-change"
        reg(ws)[b]  # registered
        state_path = ws.sys / ".orchestra" / "state.json"
        s = json.loads(state_path.read_text())
        decisions.registry(s, DB)[b]["scope"] = f"change:{change}"
        decisions.drop_change(s, DB, change)
        assert b not in decisions.registry(s, DB)
        gone = decisions.registry(s, DB)[a]
        assert not gone.get("superseded_by") and gone["retired"]
        rows = {r["id"]: r for r in ws.issues(DB).values()}
        assert decisions.state_of(DB, a, gone, rows[a]) == "retired"
        assert not app_decisions.select(
            decisions.registry(s, DB), rows, areas=set(), change=None, db=DB
        )


def _retire_untouched(ws, log, before_state, result, needle):
    assert result.returncode == 2, result.stderr
    assert needle in result.stderr
    now = (ws.sys / ".orchestra" / "state.json").read_text()
    assert json.loads(now) == json.loads(before_state)
    assert "comments" not in _bd_calls(log)


@pytest.mark.parametrize("bad", ["-x", "a" * 201, "has space", "x;rm"])
def test_req371_retire_refuses_malformed_ids_before_bd(workspace, monkeypatch, tmp_path, bad):
    ws = workspace()
    _accepted(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    before = (ws.sys / ".orchestra" / "state.json").read_text()
    log.unlink(missing_ok=True)
    result = run(ws, "retire", "--reason", "x", "--", bad)
    _retire_untouched(ws, log, before, result, "decisions retire: ")
    assert not log.exists() or log.read_text() == ""


def test_req371_retire_refuses_a_malformed_by_before_bd(workspace, monkeypatch, tmp_path):
    ws = workspace()
    a, _ = _accepted(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    before = (ws.sys / ".orchestra" / "state.json").read_text()
    log.unlink(missing_ok=True)
    result = run(ws, "retire", a, "--by=-x", "--reason", "x")
    _retire_untouched(ws, log, before, result, "decisions retire: -x: ")
    assert not log.exists() or log.read_text() == ""


def test_req371_retire_refuses_an_id_of_another_repos_registry(workspace, monkeypatch, tmp_path):
    ws = workspace()
    a, _ = _accepted(ws)
    path = ws.sys / ".orchestra" / "state.json"
    data = json.loads(path.read_text())
    data["decisions"]["csaf-pipeline"] = {"other-1": dict(data["decisions"][DB][a])}
    path.write_text(json.dumps(data))
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    before = path.read_text()
    log.unlink(missing_ok=True)
    result = run(ws, "retire", "other-1", "--reason", "x")
    _retire_untouched(ws, log, before, result, "decisions retire: other-1: not registered")
    result = run(ws, "retire", a, "--by", "other-1", "--reason", "x")
    _retire_untouched(ws, log, before, result, "decisions retire: other-1: not registered")
    assert not log.exists() or log.read_text() == ""


@pytest.mark.parametrize(
    ("reason", "stored"),
    [
        ("one\u2028two", "onetwo"),
        ("one\u0085two", "onetwo"),
        ("  padded \x07 \t", "padded"),
        ("r" * 250, "r" * 200),
    ],
)
def test_req372_reason_cut_and_cleaned(workspace, reason, stored):
    ws = workspace()
    a, _ = _accepted(ws)
    result = run(ws, "retire", a, "--reason", reason)
    assert result.returncode == 0, result.stderr
    assert reg(ws)[a]["retired"]["reason"] == stored
    text = ws.issues(DB)[a]["comments"][-1]["text"]
    assert text == f"Retired (orch decisions retire): {stored}"


def test_req371_retired_ids_leave_the_next_prompt_part(workspace):
    from beads_orch.app.state_text import decisions_text

    ws = workspace()
    a, b = _accepted(ws)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    ticket = {"id": "t-1", "title": "T", "description": "d", "labels": []}
    before = decisions_text(DB, ticket)
    assert f"({a})" in before and f"({b})" in before
    assert run(ws, "retire", a, "--reason", "old").returncode == 0
    after = decisions_text(DB, ticket)
    assert a not in after and f"({b})" in after
