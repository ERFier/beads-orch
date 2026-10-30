"""Decision registry: entry loading and record state (ADR-0074, REQ-358)."""

from __future__ import annotations

import json

import pytest

from beads_orch import decisions
from beads_orch.config import C
from beads_orch.state import load_state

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
        ("x-1", good(areas=["Bad Area"]), False),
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


def test_req358_entry_load_missing_map(st):
    assert load_state()["decisions"] == {}


def _row(text="t", typ="decision"):
    return {"id": "x-1", "title": text, "description": "d", "issue_type": typ}


@pytest.mark.parametrize(
    ("entry", "row", "want"),
    [
        (good(sha=decisions.digest("t", "d")), _row(), "ok"),
        (good(sha=decisions.digest("t", "d")), _row("other"), "changed"),
        (good(), None, "missing"),
        (good(sha=decisions.digest("t", "d"), superseded_by="x-9"), _row(), "superseded by x-9"),
        (good(sha=decisions.digest("t", "d")), _row(typ="task"), "changed"),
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
    res = {"status": "done"} if field is None else {"status": "done", "decision": field}
    s = {"decisions": _sup()}
    if reason is None or isinstance(reason, dict):
        assert decisions.check(res, "app", s) == reason
        return
    with pytest.raises(ValueError) as e:
        decisions.check(res, "app", s)
    assert str(e.value).startswith(reason)
