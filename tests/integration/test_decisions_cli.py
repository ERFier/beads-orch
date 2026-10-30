"""Human decision commands against temporary repositories and offline Beads fakes."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from beads_orch import cli, decisions
from beads_orch.config import C
from beads_orch.util import git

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
        original = decisions.beads.bd_create
        count = 0

        def fail_second(*args, **kw):
            nonlocal count
            count += 1
            if count == 2:
                if case == "interrupt":
                    raise KeyboardInterrupt
                raise RuntimeError("bd create failed")
            return original(*args, **kw)

        monkeypatch.setattr(decisions.beads, "bd_create", fail_second)
        args = cli.build_parser().parse_args(["decisions", "import", "--repo", DB, str(log)])
        if case == "interrupt":
            with pytest.raises(KeyboardInterrupt):
                args.f(args)
        else:
            assert args.f(args) == 1
        second = decisions.entries(log)[1].key
        if case == "failure":
            assert second in capsys.readouterr().err
        assert len(reg(ws)) == 1
        monkeypatch.setattr(decisions.beads, "bd_create", original)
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
        for e in decisions.entries(log):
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
        f"import:{e.key}" for e in decisions.entries(log)
    }
    assert {e["adr"] for e in before.values()} == {"ADR-0014", None}
    rows = ws.issues(DB)
    for rid, entry in before.items():
        row = rows[rid]
        assert row["issue_type"] == "decision" and row["status"] == "closed"
        assert row["priority"] == 4 and row["labels"] == ["decision"]
        assert entry["scope"] == "base" and entry["areas"] == []
        assert entry["superseded_by"] is None
        assert entry["sha"] == decisions.digest(row["title"], row["description"])
        assert f"from {log}" in row["description"]
    if case == "second":
        result = run(ws, "import", str(log))
        assert result.returncode == 0
        assert reg(ws) == before
        for e in decisions.entries(log):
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


@pytest.mark.parametrize("case", ["list", "lost", "task"])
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
        assert entry["sha"] == decisions.digest(row["title"], row["description"])
        assert entry["source"] == "accept" and entry["scope"] == "base"
        assert decisions.select(reg(ws), ws.issues(DB), areas=set(), change=None, db=DB)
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
