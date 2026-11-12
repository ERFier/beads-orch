"""Decision registry: entry loading and record state (ADR-0074, REQ-358)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import decisions as app_decisions
from beads_orch.core import decisions as core_decisions
from beads_orch.platform.config import C
from beads_orch.store import decisions
from beads_orch.store.state import load_state

SHA = "a" * 64


def good(**kw):
    e = {
        "sha": SHA,
        "date": "2026-10-30",
        "adr": "ADR-0074",
        "areas": ["state"],
        "change": None,
        "scope": "base",
        "superseded_by": None,
        "retired": None,
        "source": "ticket:x-1",
    }
    e.update(kw)
    return e


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


@pytest.mark.parametrize(
    ("rid", "entry", "kept"),
    [
        ("x-1", good(), True),
        ("x-1", good(scope="change:foo", change="foo"), True),
        ("-x", good(), False),
        ("x-1", good(sha="abc"), False),
        ("x-1", good(sha="A" * 64), False),
        ("x-1", good(scope="elsewhere"), False),
        ("x-1", good(scope="change:../x"), False),
        ("x-1", good(change="../x"), False),
        ("x-1", good(change="..", scope="change:.."), False),
        ("x-1", good(change="a\\b", scope="change:a\\b"), False),
        ("x-1", good(change="c++", scope="change:c++"), True),
        ("x-1", good(change="café", scope="change:café"), True),
        ("x-1", good(areas=["Bad Area"]), False),
        ("x-1", good(retired={"date": "2026-10-30", "reason": "Same rule"}), True),
        (
            "x-1",
            good(retired={"date": "2026-10-30", "reason": "Same rule", "extra": "ignored"}),
            True,
        ),
        ("x-1", good(retired="x"), False),
        ("x-1", good(retired={"date": "2026-02-30", "reason": "Same rule"}), False),
        ("x-1", good(retired={"date": "2026-10-30", "reason": ""}), False),
        ("x-1", good(retired={"date": "2026-10-30", "reason": "x" * 201}), False),
        ("x-1", {k: v for k, v in good().items() if k != "retired"}, True),
        ("x-1", "nope", False),
    ],
)
def test_req358_entry_load(st, capsys, rid, entry, kept):
    doc = {"decisions": {"db": {rid: entry, "x-2": good()}}}
    (st / "state.json").write_text(json.dumps(doc))
    reg = load_state()["decisions"]["db"]
    assert reg["x-2"] == good()
    assert (rid in reg) is kept
    assert ("dropped" in capsys.readouterr().out) is (not kept)
    if rid == "x-1" and kept:
        if "retired" not in entry:
            assert reg[rid]["retired"] is None
        elif isinstance(entry["retired"], dict):
            assert reg[rid]["retired"] == {
                "date": entry["retired"]["date"],
                "reason": entry["retired"]["reason"],
            }


def test_req358_entry_load_missing_map(st):
    assert load_state()["decisions"] == {}


def _row(text="t", typ="decision"):
    return {"id": "x-1", "title": text, "description": "d", "issue_type": typ}


@pytest.mark.parametrize(
    ("entry", "row", "want"),
    [
        (good(sha=core_decisions.digest("t", "d")), _row(), "ok"),
        (good(sha=core_decisions.digest("t", "d")), _row("other"), "changed"),
        (good(), None, "missing"),
        (
            good(sha=core_decisions.digest("t", "d"), superseded_by="x-9"),
            _row(),
            "superseded by x-9",
        ),
        (
            good(
                sha=core_decisions.digest("t", "d"), retired={"date": "2026-10-30", "reason": "x"}
            ),
            _row(),
            "retired",
        ),
        (
            good(
                sha=core_decisions.digest("t", "d"),
                superseded_by="x-9",
                retired={"date": "2026-10-30", "reason": "x"},
            ),
            _row(),
            "superseded by x-9",
        ),
        (good(retired={"date": "2026-10-30", "reason": "x"}), None, "missing"),
        (good(sha=core_decisions.digest("t", "d")), _row(typ="task"), "changed"),
    ],
)
def test_req358_state_of(entry, row, want, capsys):
    decisions._warned.clear()
    assert decisions.state_of("db", "x-1", entry, row) == want
    assert decisions.state_of("db", "x-1", entry, row) == want
    assert capsys.readouterr().out.count("changed since it was recorded") == (
        1 if want == "changed" else 0
    )


def _sup(**kw):
    return {"app": {"app-1": good(), "app-2": good(superseded_by="app-1")}}


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        (None, None),
        (
            {"text": "Imports run in one process", "areas": ["import"]},
            {
                "text": "Imports run in one process",
                "adr": None,
                "areas": ["import"],
                "supersedes": [],
            },
        ),
        ({"text": "x" * 601}, "decision: text is longer"),
        ({"text": "a\nb"}, "decision: text must be on one line"),
        ({"text": ""}, "decision: text is empty"),
        ({"text": "ok", "adr": "ADR-1"}, "decision: adr"),
        ({"text": "ok", "areas": list("abcdef")}, "decision: areas has more"),
        ({"text": "ok", "areas": ["Bad Name"]}, "decision: area names"),
        ({"text": "ok", "supersedes": ["app-999"]}, "decision: app-999 is not a registered"),
        ({"text": "ok", "supersedes": ["app-2"]}, "decision: app-2 is already superseded"),
        ({"text": "-rf"}, "decision: text must not start with -"),
        (
            {"text": "a\x1b[31m $(rm -rf ~)", "supersedes": ["app-1"]},
            {
                "text": "a?[31m $(rm -rf ~)",
                "adr": None,
                "areas": [],
                "supersedes": ["app-1"],
            },
        ),
    ],
)
def test_req359_check(field, reason):
    _check(field, reason)


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ({"text": "ok", "supersedes": ["-x"]}, "decision: -x is not a registered"),
        ({"text": "ok", "supersedes": ["app-1", "app-1"]}, "decision: supersedes has duplicates"),
        ({"text": "ok", "areas": ["../x"]}, "decision: area names"),
        ({"text": "ok", "areas": ["a" * 41]}, "decision: area names"),
        (
            {"text": "ok", "areas": ["a" * 40]},
            {"text": "ok", "adr": None, "areas": ["a" * 40], "supersedes": []},
        ),
    ],
)
def test_req362_check(field, reason):
    _check(field, reason)


def _check(field, reason):
    res = {"status": "done"} if field is None else {"status": "done", "decision": field}
    s = {"decisions": _sup()}
    if reason is None or isinstance(reason, dict):
        assert app_decisions.check(res, "app", s) == reason
        return
    with pytest.raises(ValueError) as e:
        app_decisions.check(res, "app", s)
    assert str(e.value).startswith(reason)


def _rows(ids, **desc):
    return {
        i: {
            "id": i,
            "issue_type": "decision",
            "title": i,
            "description": desc.get(i, f"Text {i}") + "\n\nSource: x",
        }
        for i in ids
    }


def _entry(rows, rid, **kw):
    r = rows[rid]
    return good(sha=core_decisions.digest(r["title"], r["description"]), **kw)


@pytest.mark.parametrize("case", ["no-adr", "area", "bound", "control"])
def test_req363_select(case):
    ids = ["a", "b", "c", "d", "e", "f", "g"]
    long = "word " * 200
    rows = _rows(ids, a=long)
    kw = {"areas": {"import"}, "change": "c1", "db": "db"}
    ents = {
        "a": _entry(rows, "a", adr=None, date="2026-10-01", areas=[]),
        "b": _entry(rows, "b", adr=None, date="2026-10-05", areas=[]),
        "c": _entry(rows, "c", adr="ADR-0001", date="2026-10-03", areas=["import"]),
        "d": _entry(rows, "d", adr="ADR-0001", date="2026-10-04", areas=["ui"]),
        "e": _entry(rows, "e", adr=None, date="2026-10-06", scope="change:c1"),
        "f": _entry(rows, "f", adr=None, date="2026-10-07", scope="change:other"),
        "g": _entry(rows, "g", adr=None, date="2026-10-08", superseded_by="b"),
    }
    rows["c"]["description"] = "edited"  # changed since it was recorded
    ents["b"]["adr"] = None
    if case == "no-adr":
        lines = app_decisions.select({k: ents[k] for k in "abefg"}, rows, **kw)
        assert [ln.rsplit("(", 1)[1] for ln in lines] == ["b)", "a)", "e)"]
        assert lines[1] == f"- 2026-10-01 {long.strip()[:400]} (a)"
        assert len(long.strip()[:400]) == 400
    elif case == "area":
        rows["c"]["description"] = "Text c\n\nSource: x"
        ents["c"]["sha"] = core_decisions.digest("c", rows["c"]["description"])
        lines = app_decisions.select({k: ents[k] for k in "cd"}, rows, **kw)
        assert lines == ["- 2026-10-03 [ADR-0001] Text c (c)"]
    elif case == "control":
        rows["a"]["description"] = ("word\x1b[31m " * 120) + "\n\nSource: x"
        ents["a"]["sha"] = core_decisions.digest("a", rows["a"]["description"])
        (line,) = app_decisions.select({"a": ents["a"]}, rows, **kw)
        body = line.split(" ", 2)[2].rsplit(" (a)", 1)[0]
        assert 0 < len(body) <= 400 and "\x1b" not in body
    else:
        lines = app_decisions.select(ents, rows, **{**kw, "areas": set()}, limit=60)
        assert lines[-1] == "- (2 more decisions left out; orch decisions list --repo db)"
        assert sum(len(ln) + 1 for ln in lines[:-1]) <= 60


def test_req372_select_leaves_out_retired():
    rows = _rows(["x-1"])
    entry = _entry(
        rows, "x-1", adr=None, areas=[], retired={"date": "2026-10-30", "reason": "Same rule"}
    )
    assert app_decisions.select({"x-1": entry}, rows, areas=set(), change=None, db="db") == []
    del entry["retired"]
    assert len(app_decisions.select({"x-1": entry}, rows, areas=set(), change=None, db="db")) == 1


@pytest.mark.parametrize(
    "case", ["log", "folder", "hostile", "dash", "invalid-date", "invalid-adr"]
)
def test_req364_entries(tmp_path, monkeypatch, capsys, case):
    import hashlib
    from types import SimpleNamespace

    monkeypatch.setattr("beads_orch.store.decisions._today", lambda: "2026-10-30")
    monkeypatch.setattr("beads_orch.app.decisions._today", lambda: "2026-10-30")
    if case == "folder":
        (tmp_path / "0015-first.md").write_text("intro\n# Strategies\n# Later\n")
        (tmp_path / "README.md").write_text("# Ignored\n")
        (tmp_path / "0003-x.md").mkdir()
        calls = []

        def git(*args, **kw):
            calls.append((args, kw))
            return SimpleNamespace(stdout="2026-10-20\n")

        monkeypatch.setattr(app_decisions, "git", git)
        assert app_decisions.entries(tmp_path) == [
            core_decisions.Entry(
                "ADR-0015", "2026-10-20", "ADR-0015", f"Strategies see {tmp_path / '0015-first.md'}"
            )
        ]
        assert calls == [(("log", "-1", "--format=%cs", "--", "0015-first.md"), {"cwd": tmp_path})]
        monkeypatch.setattr(app_decisions, "git", lambda *a, **kw: SimpleNamespace(stdout=""))
        assert app_decisions.entries(tmp_path)[0].date == "2026-10-30"
        return
    path = tmp_path / "log.md"
    if case in ("invalid-date", "invalid-adr"):
        path.write_text(
            "- 2026-02-30 [ADR-0014] Valid text\n" if case == "invalid-date" else "unused"
        )
        entry = (
            app_decisions.entries(path)[0]
            if case == "invalid-date"
            else core_decisions.Entry("ADR-1000000", "2026-10-30", "ADR-1000000", "Valid text")
        )
        assert entry.date == "2026-10-30"
        calls = []
        monkeypatch.setattr(app_decisions, "create", lambda *a, **kw: calls.append(a))
        if case == "invalid-date":
            entry = core_decisions.Entry(entry.key, "2026-02-30", entry.adr, entry.text)
        assert app_decisions.import_entries({}, "db", [entry], [], False, str(path)) == 2
        assert entry.key in capsys.readouterr().err
        assert not calls
        return
    text = {"log": "Plain", "hostile": "ESC\x1b TEST: rm -rf ~", "dash": "-rf"}[case]
    path.write_text(
        "# Skipped\nnot a decision\n- 2026-10-12 [ADR-0014] Single-repo mode\n"
        "- 2026-10-20 Dated\n- " + text + "\n"
    )
    got = app_decisions.entries(path)
    key = "log:" + hashlib.sha256(text.encode()).hexdigest()[:12]
    assert got == [
        core_decisions.Entry("ADR-0014", "2026-10-12", "ADR-0014", "Single-repo mode"),
        core_decisions.Entry(
            "log:" + hashlib.sha256(b"Dated").hexdigest()[:12], "2026-10-20", None, "Dated"
        ),
        core_decisions.Entry(key, "2026-10-30", None, text.replace("\x1b", "?")),
    ]
    if case == "dash":
        assert app_decisions.import_entries({}, "db", got[-1:], [], False, str(path)) == 2
        assert key in capsys.readouterr().err


@pytest.mark.parametrize("action", [None, "import", "list", "accept"])
def test_req357_no_agent_command(st, monkeypatch, capsys, action):
    import argparse

    from beads_orch.app.cli import agent as agentcli
    from beads_orch.app.cli import main
    from beads_orch.app.cli import parser as cli_parser

    if action is not None:
        before = '{"decisions": {"db": {}}}'
        (st / "state.json").write_text(before)
        monkeypatch.setattr("beads_orch.app.cli.main.find_config", lambda _: st / "orch.toml")
        monkeypatch.setattr("beads_orch.app.cli.parser.find_config", lambda _: st / "orch.toml")
        monkeypatch.setattr("beads_orch.app.cli.checks.find_config", lambda _: st / "orch.toml")
        monkeypatch.setattr("beads_orch.app.cli.show.find_config", lambda _: st / "orch.toml")
        monkeypatch.setattr(C, "load", lambda _: None)
        monkeypatch.setattr(C, "path", st / "orch.toml", raising=False)
        monkeypatch.setattr("beads_orch.app.cli.main.own_agent_workspace", lambda _: True)
        monkeypatch.setattr("beads_orch.app.cli.checks.own_agent_workspace", lambda _: True)
        calls = []
        monkeypatch.setattr("beads_orch.adapters.beads.bd.bd", lambda *a, **kw: calls.append(a))

        def forbidden():
            pytest.fail("state or plugins accessed before agent refusal")

        monkeypatch.setattr("beads_orch.app.cli.parser.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.checks.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.show.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.control.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.status.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.approve.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.questions.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.work.load_state", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.main.load_plugins", forbidden)
        monkeypatch.setattr("beads_orch.app.cli.checks.load_plugins", forbidden)
        args = ["decisions", action, "--repo", "db"]
        extra = {
            "import": ["source.md"],
            "accept": ["app-1"],
            "retire": ["app-1", "--reason", "x"],
        }
        args += extra.get(action, [])
        with pytest.raises(SystemExit) as error:
            main.main(args)
        assert error.value.code == 2
        assert capsys.readouterr().err.strip() == (
            "orch decisions: dispatcher commands are not available inside an agent run"
        )
        assert not calls
        assert (st / "state.json").read_text() == before
        return
    parser = agentcli.build_parser()
    choices = next(a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert "decisions" not in choices
    with pytest.raises(SystemExit) as error:
        parser.parse_args(["decisions", "import"])
    assert error.value.code == 2
    with pytest.raises(SystemExit) as error:
        cli_parser.build_parser().parse_args(["decisions", "--help"])
    assert error.value.code == 0
    help_text = capsys.readouterr().out
    assert all(name in help_text for name in ("import", "list", "accept"))


@pytest.mark.parametrize(
    "tail",
    [
        ["app-1", "--reason", "x"],
        ["app-1", "--by", "app-2", "--reason", "x"],
        ["app-1", "app-2", "app-3", "--reason", "x"],
        ["app-1", "--reason", "\x1b"],
    ],
)
def test_req371_retire_refused_in_agent_run_for_every_shape(st, monkeypatch, capsys, tail):
    from beads_orch.app.cli import main

    before = '{"decisions": {"db": {}}}'
    (st / "state.json").write_text(before)
    monkeypatch.setattr("beads_orch.app.cli.main.find_config", lambda _: st / "orch.toml")
    monkeypatch.setattr("beads_orch.app.cli.parser.find_config", lambda _: st / "orch.toml")
    monkeypatch.setattr("beads_orch.app.cli.checks.find_config", lambda _: st / "orch.toml")
    monkeypatch.setattr("beads_orch.app.cli.show.find_config", lambda _: st / "orch.toml")
    monkeypatch.setattr(C, "load", lambda _: None)
    monkeypatch.setattr(C, "path", st / "orch.toml", raising=False)
    monkeypatch.setattr("beads_orch.app.cli.main.own_agent_workspace", lambda _: True)
    monkeypatch.setattr("beads_orch.app.cli.checks.own_agent_workspace", lambda _: True)
    calls = []
    monkeypatch.setattr("beads_orch.adapters.beads.bd.bd", lambda *a, **kw: calls.append(a))

    def forbidden():
        pytest.fail("state or plugins accessed before agent refusal")

    monkeypatch.setattr("beads_orch.app.cli.parser.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.checks.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.control.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.status.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.approve.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.questions.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.main.load_plugins", forbidden)
    monkeypatch.setattr("beads_orch.app.cli.checks.load_plugins", forbidden)
    with pytest.raises(SystemExit) as error:
        main.main(["decisions", "retire", "--repo", "db", *tail])
    assert error.value.code == 2
    assert capsys.readouterr().err.strip() == (
        "orch decisions: dispatcher commands are not available inside an agent run"
    )
    assert not calls
    assert (st / "state.json").read_text() == before
