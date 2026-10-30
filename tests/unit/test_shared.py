"""REQ-413: orch's instance id (ADR-0081 Decision 6)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from beads_orch import config, shared, util
from beads_orch.config import C

PATTERN = re.compile(r"^orch-[0-9a-f]{12}$")


def test_req413_instance_id(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(shared, "_cache", {})
    first = shared.instance_id()
    assert PATTERN.match(first)
    assert (tmp_path / "instance").read_text().strip() == first

    shared._cache.clear()  # a new process rereads the file and keeps the id
    assert shared.instance_id() == first
    assert "replaced" not in capsys.readouterr().out

    (tmp_path / "instance").write_text("not an id\n")
    shared._cache.clear()
    fresh = shared.instance_id()
    assert PATTERN.match(fresh) and fresh != first
    assert (tmp_path / "instance").read_text().strip() == fresh
    assert "not an instance id, replaced by" in capsys.readouterr().out


def test_req410_record_of():
    entry = {
        "attempts": 2,
        "review_rounds": 1,
        "sendbacks": 0,
        "replans": 0,
        "history": [f"h{n}" for n in range(25)],
        "findings": "f",
        "branch": "feature/x",
        "session": "local",
        "last_gate": "x",
        "gate_ok": True,
        "approval": {"a": 1},
    }
    text = shared.record_of(entry, "t-1")
    record = json.loads(text)
    assert set(record) == {"v", "review_of", *(f for f in shared.SHARED_FIELDS if f in entry)}
    assert record["v"] == 1 and record["review_of"] == "t-1"
    assert record["history"] == [f"h{n}" for n in range(5, 25)]
    assert text == json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    assert "sent_back" not in record and "questions_at_replan" not in record
    assert "review_of" not in json.loads(shared.record_of(entry))

    big = dict(entry, history=["x" * 1000 for _ in range(25)])
    dropped = json.loads(shared.record_of(big))
    assert 0 < len(dropped["history"]) < 20 and dropped["findings"] == "f"

    huge = dict(entry, history=["y" * 1000 for _ in range(5)], findings="é" * 20000)
    cut = shared.record_of(huge)
    assert len(cut.encode()) <= 16384
    parsed = json.loads(cut)
    assert parsed["history"] == [] and 0 < len(parsed["findings"]) < 20000


def _fake_git(*args, cwd, check=True, timeout=None):
    ok = ".." not in args[-1]
    return subprocess.CompletedProcess(args, 0 if ok else 1, "", "")


def _row(orch, tid="t1"):
    return {"id": tid, "metadata": {"orch": orch}}


def _local(attempts=0, branch=None, history=()):
    return {
        "index": {},
        "tickets": {
            "d:t1": {
                "attempts": attempts,
                "history": list(history),
                "findings": None,
                "branch": branch,
            }
        },
    }


@pytest.mark.parametrize(
    ("local", "orch", "want", "logged"),
    [
        (
            "lost",
            json.dumps({"v": 1, "attempts": 2, "branch": "feature/t1-x"}),
            (2, "feature/t1-x"),
            "",
        ),
        (
            3,
            json.dumps({"v": 1, "attempts": 0}),
            (3, None),
            "attempts in Beads (0) below local (3)",
        ),
        (0, json.dumps({"v": 1, "branch": "feature/u-y"}), (0, None), "ignored"),
        (1, "not json", (1, None), "ignored"),
        (1, {"v": 2, "attempts": 9}, (1, None), "ignored"),
        (1, {"v": 1.0, "attempts": 9}, (1, None), "ignored"),
        (
            "lost",
            {"v": 1, "sent_back": {"tree": "tree", "base": "base", "extra": "drop"}},
            (0, None),
            "",
        ),
        (0, json.dumps({"v": 1, "branch": "feature/t1..x"}), (0, None), "ignored"),
        (0, {"v": 1, "attempts": 4, "branch": "feature/t1-x"}, (4, "feature/t1-x"), ""),
        (0, {"v": 1, "branch": "feature/t12-x"}, (0, None), "ignored"),
        (0, {"v": 1, "branch": "feature/t1.3-x"}, (0, None), "ignored"),
        (1, {"v": 1, "attempts": "9"}, (1, None), ""),
        (1, {"v": 1, "history": [1, {"a": 2}], "sent_back": {"x": 1}}, (1, None), ""),
    ],
    ids=[
        "local-copy-lost",
        "lowered-counter",
        "foreign-branch",
        "not-json",
        "wrong-version",
        "float-version",
        "sent-back-known-fields-only",
        "bad-ref-format",
        "object",
        "prefix-id-branch",
        "child-id-branch",
        "wrong-type",
        "history-or-sent-back-wrong-shape",
    ],
)
def test_req411_adopt(monkeypatch, capsys, local, orch, want, logged):
    monkeypatch.setattr(util, "git", _fake_git)
    monkeypatch.setattr(config, "repo_path", lambda db: Path("."))
    monkeypatch.setattr(shared, "_logged", set())
    s = {"index": {}, "tickets": {}} if local == "lost" else _local(local)
    shared.adopt(s, "d", _row(orch))
    st = s["tickets"]["d:t1"] if s["tickets"] else {"attempts": 0, "branch": None}
    assert (st["attempts"], st["branch"]) == want
    assert all(isinstance(h, str) for h in st.get("history", []))
    if local == "lost" and isinstance(orch, dict) and "sent_back" in orch:
        assert st["sent_back"] == {"tree": "tree", "base": "base"}
    else:
        assert not st.get("sent_back")
    out = capsys.readouterr().out
    assert logged in out
    if not logged:
        assert "ignored" not in out


@pytest.mark.parametrize(
    ("tid", "parent", "want"),
    [("t.3", "t", "t"), ("t.3", "u", None), ("t", "t", None), ("t.x", "t", None)],
    ids=["parent", "foreign-parent", "no-dot", "non-numeric-suffix"],
)
def test_req412_review_of_parent(capsys, tid, parent, want):
    row = _row({"v": 1, "review_of": parent}, tid)
    assert shared.review_of(row) == want
    out = capsys.readouterr().out
    if want is None:
        assert f"{tid}: review_of {parent} is not its parent; ignored" in out
    else:
        assert not out
