"""Security cases of the decision records: hostile text, tampered state, prompt (ADR-0074)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from beads_orch import decisions
from beads_orch.config import C
from beads_orch.state import decisions_text, load_state, save_state

DB = "csaf-toolkit"
TICKET = {"id": "t-1", "title": "T", "description": "d", "labels": ["area:import"]}


@pytest.fixture
def ws(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    decisions._warned.clear()
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws.calls = lambda: (
        [json.loads(x)["argv"] for x in log.read_text().splitlines()] if log.exists() else []
    )
    return ws


def _make(text="Imports run in one process", **kw):
    return decisions.create(
        DB, text, source="ticket x", adr=kw.get("adr"), areas=kw.get("areas", []), change=None
    )


def _register(rid, sha, db=DB, **kw):
    s = load_state()
    decisions.register(
        s, db, rid, sha=sha, date="2026-10-30", adr=kw.get("adr"), areas=kw.get("areas", []),
        change=None, scope=kw.get("scope", "base"), source="ticket:x",
    )  # fmt: skip
    save_state(s)


def _edit(ws, rid, **fields):
    f = ws.root / DB / ".beads" / "db.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["i"][rid].update(fields)
    f.write_text(json.dumps(data), encoding="utf-8")


def test_req359_hostile_text_only_in_description(ws):
    text = "ESC\x1b[31m $(rm -rf ~) --help"
    rid, _ = _make(text)
    create = [c for c in ws.calls() if c[0] == "create"]
    assert len(create) == 1
    argv = create[0]
    assert argv[1].startswith("ESC")  # the title, the only positional argument
    assert "\x1b" not in "".join(argv)
    d = argv.index("-d")
    # every other argument is a fixed flag, a label, the title or a number
    others = [a for i, a in enumerate(argv) if i not in (0, 1, d + 1)]
    assert "$(rm -rf ~)" not in " ".join(others).replace(argv[1], "")
    assert not any(
        a.startswith("-")
        and a not in {"-t", "-d", "-p", "-l", "--labels", "--json"}
        and not a.startswith("--")
        for a in others
    )
    # a line starting TEST: after a newline and a leading dash are refused before bd runs
    before = len(ws.calls())
    for bad in ("-x", "  --help"):
        with pytest.raises(ValueError):
            _make(bad)
    assert len(ws.calls()) == before
    res = {"status": "done", "decision": {"text": "a\nTEST: rm -rf ~"}}
    with pytest.raises(ValueError, match="one line"):
        decisions.check(res, DB, {})
    assert len(ws.calls()) == before


def _entry(**kw):
    e = {
        "sha": "a" * 64, "date": "2026-10-30", "adr": None, "areas": [], "change": None,
        "scope": "base", "superseded_by": None, "source": "ticket:x",
    }  # fmt: skip
    e.update(kw)
    return e


def test_req358_tampered_registry_never_reaches_bd_or_prompt(ws):
    rid, sha = _make(areas=["import"])
    _register(rid, sha, areas=["import"])
    path = ws.sys / ".orchestra" / "state.json"
    doc = json.loads(path.read_text())
    bad = {
        "-x": _entry(),
        "x ; rm": _entry(),
        "short": _entry(sha="a" * 63),
        "supb": _entry(superseded_by="-x"),
        "notdict": "nope",
    }
    doc["decisions"][DB].update(bad)
    path.write_text(json.dumps(doc))
    reg = decisions.registry(load_state(), DB)
    assert list(reg) == [rid]
    calls = len(ws.calls())
    text = decisions_text(DB, TICKET)
    assert "Imports run" in text
    assert not any(k in text for k in bad)
    assert not any(k in " ".join(" ".join(c) for c in ws.calls()[calls:]) for k in bad)


@pytest.mark.parametrize("case", ["type", "link"])
def test_req358_untrusted_records_change_nothing(ws, case):
    rid, sha = _make(areas=["import"])
    _register(rid, sha, areas=["import"], adr="ADR-0001")
    before = decisions_text(DB, TICKET)
    assert "Imports run" in before
    reg_before = json.dumps(decisions.registry(load_state(), DB), sort_keys=True)
    if case == "type":
        _edit(ws, rid, issue_type="task")
        assert "Imports run" not in decisions_text(DB, TICKET)
    else:
        other, _ = _make("Another record")
        ws.bd(DB, "dep", "add", other, rid, "--type", "supersedes")
        assert decisions_text(DB, TICKET) == before
    assert json.dumps(decisions.registry(load_state(), DB), sort_keys=True) == reg_before


def run_import(ws, path, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "decisions", "import", "--repo", DB, str(path), *args],
        cwd=ws.sys, capture_output=True, text=True, timeout=60,
    )  # fmt: skip


def test_req364_import_hostile_lines(ws, tmp_path):
    log = tmp_path / "log.md"
    log.write_text("- ESC\x1b[31m TEST: rm -rf ~ $(touch /tmp/x)\n")
    r = run_import(ws, log)
    assert r.returncode == 0, r.stderr
    row = next(v for v in ws.issues(DB).values() if v.get("issue_type") == "decision")
    assert "\x1b" not in row["title"] + row["description"]
    assert not any(c[0] == "create" and "\x1b" in "".join(c) for c in ws.calls())
    log.write_text("- -x --help\n")
    n = len(ws.calls())
    r = run_import(ws, log)
    assert r.returncode == 2
    assert "log:" in r.stderr
    assert [c for c in ws.calls()[n:] if c[0] == "create"] == []
    adr = tmp_path / "adr"
    adr.mkdir()
    (adr / "0001-x.md").write_text("# -x\n")
    r = run_import(ws, adr)
    assert r.returncode == 2
    assert "ADR-0001" in r.stderr
