"""REQ-413: orch's instance id (ADR-0081 Decision 6)."""

from __future__ import annotations

import copy
import json
import re
import subprocess
from pathlib import Path

import pytest

from beads_orch.app import shared as app_shared
from beads_orch.app.kinds import review
from beads_orch.platform import config, instance, util
from beads_orch.platform.config import C
from beads_orch.store import shared

PATTERN = re.compile(r"^orch-[0-9a-f]{12}$")


def test_req413_instance_id(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(instance, "_cache", {})
    first = instance.instance_id()
    assert PATTERN.match(first)
    assert (tmp_path / "instance").read_text().strip() == first

    instance._cache.clear()  # a new process rereads the file and keeps the id
    assert instance.instance_id() == first
    assert "replaced" not in capsys.readouterr().out

    (tmp_path / "instance").write_text("not an id\n")
    instance._cache.clear()
    fresh = instance.instance_id()
    assert PATTERN.match(fresh) and fresh != first
    assert (tmp_path / "instance").read_text().strip() == fresh
    assert "not an instance id, replaced by" in capsys.readouterr().out


@pytest.mark.parametrize(
    "content",
    [
        "orch-0123456789abXYZ\n",
        "orch-0123456789ab\ngarbage\n",
        "orch-0123456789ab orch-x\n",
        "x orch-0123456789ab\n",
    ],
    ids=["suffix", "second-line", "second-word", "prefix"],
)
def test_req413_instance_file_with_trailing_garbage_is_replaced(
    tmp_path, monkeypatch, capsys, content
):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(instance, "_cache", {})
    (tmp_path / "instance").write_text(content)
    fresh = instance.instance_id()
    assert PATTERN.match(fresh) and fresh not in content
    assert (tmp_path / "instance").read_text() == fresh + "\n"
    assert "not an instance id, replaced by" in capsys.readouterr().out


def _state_table() -> list[tuple[str, str, str]]:
    doc = (Path(__file__).resolve().parents[2] / "docs" / "architecture.md").read_text("utf-8")
    block = doc.split("\n## State\n", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in block.splitlines() if line.startswith("|")][2:]
    return [tuple(c.strip() for c in r.strip().strip("|").split("|"))[:3] for r in rows]  # type: ignore[misc]


def test_req409_every_key_is_classified():
    rows = _state_table()
    assert rows and all(len(r) == 3 and r[2].startswith(("Shared", "Local")) for r in rows)
    local = ("session", "last_gate", "gate_ok", "runs", "paused", "dispatch_pause", "index")
    local += ("notified", "beads_migrated", "<data>/instance", "pool.json", "activity.json")
    local += ("runs.jsonl", "orch.lock", "state.lock", "logs/")
    for key in local:  # a local key has a row that says Local
        assert any(key in r[0] + r[1] for r in rows if r[2].startswith("Local")), key
    for field in shared.SHARED_FIELDS:  # a shared field names its place in Beads
        assert any(
            f"`{field}`" in r[0] and "Beads" in r[2] and r[2].startswith("Shared") for r in rows
        ), field
    for key in ("wps", "decisions", "specs", "approvals", "pipeline"):
        assert any(key in r[0] + r[1] for r in rows if r[2].startswith("Shared")), key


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
    _patched = set()
    monkeypatch.setattr("beads_orch.store.shared._logged", _patched)
    monkeypatch.setattr("beads_orch.app.shared._logged", _patched)
    s = {"index": {}, "tickets": {}} if local == "lost" else _local(local)
    app_shared.adopt(s, "d", _row(orch))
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
    ("local", "row", "want", "logged"),
    [
        (_local(0), _row({"v": 1, "branch": "-t1"}), (0, None), "ignored"),
        (_local(0), _row({"v": 1, "branch": "feature/xt1-y"}), (0, None), "ignored"),
        (_local(1), _row({"v": 1, "attempts": -1}), (1, None), ""),
        (_local(1), _row({"v": 1, "attempts": True}), (1, None), ""),
        (
            _local(1, history=["old"]),
            _row(
                {
                    "v": 1,
                    "history": ["new"],
                    "findings": "f",
                    "sent_back": {"tree": "a", "base": "b"},
                }
            ),
            (1, None),
            "",
        ),
        (_local(1), {"id": "t1", "metadata": "x"}, (1, None), ""),
        (_local(1), {"id": "t1", "metadata": ["orch"]}, (1, None), ""),
    ],
    ids=[
        "branch-dash",
        "branch-substring",
        "negative-counter",
        "bool-counter",
        "history-not-fresh",
        "metadata-str",
        "metadata-list",
    ],
)
def test_req411_adopt_edge(monkeypatch, capsys, local, row, want, logged):
    monkeypatch.setattr(util, "git", _fake_git)
    monkeypatch.setattr(config, "repo_path", lambda db: Path("."))
    _patched = set()
    monkeypatch.setattr("beads_orch.store.shared._logged", _patched)
    monkeypatch.setattr("beads_orch.app.shared._logged", _patched)
    before = copy.deepcopy(local)
    app_shared.adopt(local, "d", row)
    st = local["tickets"]["d:t1"]
    assert (st["attempts"], st["branch"]) == want
    out = capsys.readouterr().out
    assert "below local" not in out
    if logged:
        assert logged in out
    else:
        assert "ignored" not in out
    assert st["history"] == before["tickets"]["d:t1"]["history"]
    assert st["findings"] is None
    assert not st.get("sent_back")
    if not isinstance(row["metadata"], dict):
        assert local == before
        assert out == ""


def test_req411_wrong_typed_counters_are_dropped_field_by_field(monkeypatch, capsys):
    monkeypatch.setattr(util, "git", _fake_git)
    monkeypatch.setattr(config, "repo_path", lambda db: Path("."))
    _patched = set()
    monkeypatch.setattr("beads_orch.store.shared._logged", _patched)
    monkeypatch.setattr("beads_orch.app.shared._logged", _patched)
    record = {
        "v": 1,
        "attempts": "9",
        "review_rounds": -1,
        "sendbacks": True,
        "replans": 2,
        "branch": "feature/t1-x",
        "findings": "kept",
    }
    s: dict = {"index": {}, "tickets": {}}
    app_shared.adopt(s, "d", _row(record))
    st = s["tickets"]["d:t1"]
    assert (st["attempts"], st["review_rounds"], st["sendbacks"]) == (0, 0, 0)
    assert st["replans"] == 2  # the valid fields of the same record still count
    assert st["branch"] == "feature/t1-x" and st["findings"] == "kept"
    assert "below local" not in capsys.readouterr().out


def test_req681_conflict_sendbacks_are_shared_and_never_adopted_below_local(monkeypatch):
    monkeypatch.setattr(util, "git", _fake_git)
    monkeypatch.setattr(config, "repo_path", lambda db: Path("."))
    _patched = set()
    monkeypatch.setattr("beads_orch.store.shared._logged", _patched)
    monkeypatch.setattr("beads_orch.app.shared._logged", _patched)
    entry = {"attempts": 0, "conflict_sendbacks": 2, "history": [], "findings": None}
    assert json.loads(shared.record_of(entry))["conflict_sendbacks"] == 2
    s = _local(0)
    s["tickets"]["d:t1"]["conflict_sendbacks"] = 2
    app_shared.adopt(s, "d", _row({"v": 1, "conflict_sendbacks": 1}))
    assert s["tickets"]["d:t1"]["conflict_sendbacks"] == 2
    app_shared.adopt(s, "d", _row({"v": 1, "conflict_sendbacks": 3}))
    assert s["tickets"]["d:t1"]["conflict_sendbacks"] == 3


def test_req411_below_local_logged_once(monkeypatch, capsys):
    monkeypatch.setattr(util, "git", _fake_git)
    monkeypatch.setattr(config, "repo_path", lambda db: Path("."))
    _patched = set()
    monkeypatch.setattr("beads_orch.store.shared._logged", _patched)
    monkeypatch.setattr("beads_orch.app.shared._logged", _patched)
    s = _local(3)
    row = _row({"v": 1, "attempts": 0})
    app_shared.adopt(s, "d", row)
    app_shared.adopt(s, "d", row)
    assert s["tickets"]["d:t1"]["attempts"] == 3
    out = capsys.readouterr().out
    assert out.count("attempts in Beads (0) below local (3)") == 1


@pytest.mark.parametrize(
    ("tid", "parent", "want"),
    [
        ("t.3", "t", "t"),
        ("t.3", "u", None),
        ("t", "t", None),
        ("t.x", "t", None),
        ("t.3", "t.3", None),
    ],
    ids=["parent", "foreign-parent", "no-dot", "non-numeric-suffix", "itself"],
)
def test_req412_review_of_parent(capsys, tid, parent, want):
    row = _row({"v": 1, "review_of": parent}, tid)
    assert shared.review_of(row) == want
    out = capsys.readouterr().out
    if want is None:
        assert f"{tid}: review_of {parent} is not its parent; ignored" in out
    else:
        assert not out


@pytest.mark.parametrize(
    ("review_of", "labels", "role", "mapped", "processed", "logged"),
    [
        ("t", ["awaiting-review", "role:impl"], "reviewer", False, True, ""),
        ("u", ["awaiting-review", "role:impl"], "reviewer", False, False, "is not its parent"),
        ("t", ["role:impl"], "reviewer", False, False, "is not a review orch requested"),
        (
            "t",
            ["awaiting-review", "role:impl", "security-sensitive"],
            "reviewer",
            False,
            False,
            "is not a review orch requested",
        ),
        (
            "t",
            ["awaiting-review", "role:impl", "security-sensitive"],
            "security-review",
            False,
            True,
            "",
        ),
        ("u", ["role:impl"], "reviewer", True, True, ""),
    ],
    ids=[
        "mapping-from-beads",
        "not-the-parent",
        "not-awaiting-review",
        "lenient-role-on-security-sensitive",
        "security-review-role",
        "local-mapping-wins",
    ],
)
def test_req412_review_of(monkeypatch, capsys, review_of, labels, role, mapped, processed, logged):
    from beads_orch.app.kinds import review

    asked: list = []

    class Stop(Exception):
        pass

    def fake_issue(db, tid):
        asked.append(tid)
        return {"id": tid, "labels": labels}

    def stop(*a, **k):
        raise Stop

    flagged: list = []
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a, **k: "main")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a, **k: "main")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a, **k: "main")
    monkeypatch.setattr("beads_orch.app.kinds.review.worktree", stop)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(app_shared, "adopt", lambda *a: None)
    monkeypatch.setattr(C, "roles", {"impl": {"review_role": "reviewer"}}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    s = {"index": {}, "tickets": {}, "reviews": {"d:t.3": "t"} if mapped else {}}
    row = _row(json.dumps({"v": 1, "review_of": review_of}), "t.3")
    if processed:
        with pytest.raises(Stop):
            review.process_review("d", row, role, {}, s)
        assert asked == ["t"] and not flagged
    else:
        review.process_review("d", row, role, {}, s)
        assert flagged == [("t.3", "review without a known ticket")]
        assert asked == ([] if review_of == "u" else ["t"])
        assert logged in capsys.readouterr().out


@pytest.mark.parametrize(
    ("review_of", "want"),
    [("t", None), ("t.3", "t.3")],
    ids=["grandparent", "nested-parent"],
)
def test_req412_review_of_nested_id(capsys, review_of, want):
    row = _row({"v": 1, "review_of": review_of}, "t.3.1")
    assert shared.review_of(row) == want
    out = capsys.readouterr().out
    if want is None:
        assert "t.3.1: review_of t is not its parent; ignored" in out
    else:
        assert not out


def _review_harness(monkeypatch, labels):
    from beads_orch.app.kinds import common as kinds

    class Stop(Exception):
        pass

    def stop(*a, **k):
        raise Stop

    asked: list = []
    flagged: list = []

    def fake_issue(db, tid):
        asked.append(tid)
        return {"id": tid, "labels": labels}

    monkeypatch.setattr("beads_orch.app.kinds.common.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a, **k: "main")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a, **k: "main")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a, **k: "main")
    monkeypatch.setattr("beads_orch.app.kinds.review.worktree", stop)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.needs_human", lambda db, rid, why: flagged.append((rid, why))
    )
    monkeypatch.setattr(app_shared, "adopt", lambda *a: None)
    monkeypatch.setattr(C, "roles", {"impl": {"review_role": "reviewer"}}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    return kinds, Stop, asked, flagged


@pytest.mark.parametrize(
    ("labels", "processed"),
    [(["awaiting-review", "role:impl"], True), (["role:impl"], False)],
    ids=["awaiting-review", "not-awaiting-review"],
)
def test_req412_nested_review_needs_guard(monkeypatch, capsys, labels, processed):
    kinds, Stop, asked, flagged = _review_harness(monkeypatch, labels)
    s: dict = {"index": {}, "tickets": {}, "reviews": {}}
    row = _row(json.dumps({"v": 1, "review_of": "t.3"}), "t.3.1")
    if processed:
        with pytest.raises(Stop):
            review.process_review("d", row, "reviewer", {}, s)
        assert asked == ["t.3"] and not flagged
    else:
        review.process_review("d", row, "reviewer", {}, s)
        assert asked == ["t.3"]
        assert flagged == [("t.3.1", "review without a known ticket")]
        assert "is not a review orch requested" in capsys.readouterr().out


def test_req412_forged_review_of_change_member(monkeypatch):
    kinds, _stop, asked, flagged = _review_harness(monkeypatch, ["role:impl", "change:x"])

    def reached(*a, **k):
        raise AssertionError("merge_or_hold reached")

    monkeypatch.setattr("beads_orch.app.kinds.work.merge_or_hold", reached)
    s: dict = {"index": {}, "tickets": {}, "reviews": {}}
    row = _row(json.dumps({"v": 1, "review_of": "t"}), "t.3")
    review.process_review("d", row, "reviewer", {}, s)
    assert asked == ["t"]
    assert flagged == [("t.3", "review without a known ticket")]
    assert s["reviews"] == {}
