"""REQ-413: orch's instance id (ADR-0081 Decision 6)."""

from __future__ import annotations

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
