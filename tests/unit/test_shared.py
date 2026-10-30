"""REQ-413: orch's instance id (ADR-0081 Decision 6)."""

from __future__ import annotations

import json
import re

from beads_orch import shared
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
