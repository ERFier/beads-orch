"""REQ-749: `statelock.rewrite_state` updates state.json under the state lock, beside other writers."""

from __future__ import annotations

import json

import pytest

from beads_orch.platform import statelock
from beads_orch.platform.config import C


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)


@pytest.mark.req("REQ-749")
def test_req749_rewrite_state_applies_fn_under_the_lock(data):
    C.state_file.parent.mkdir(parents=True, exist_ok=True)
    C.state_file.write_text(json.dumps({"remote_runs": {"db": {}}}))
    seen_lock = []

    def fn(disk: dict) -> dict:
        seen_lock.append((C.data / "state.lock").exists())
        return {**disk, "base_gate": {"count": 1}}

    statelock.rewrite_state(fn, "base gate")

    assert seen_lock == [True]
    assert not (C.data / "state.lock").exists()
    assert json.loads(C.state_file.read_text()) == {
        "remote_runs": {"db": {}},
        "base_gate": {"count": 1},
    }


@pytest.mark.req("REQ-749")
def test_req749_rewrite_state_unreadable_file_raises_and_keeps_file(data):
    C.state_file.parent.mkdir(parents=True, exist_ok=True)
    C.state_file.write_text("{not json")

    with pytest.raises(RuntimeError, match="base gate"):
        statelock.rewrite_state(lambda disk: {**disk, "base_gate": {}}, "base gate")

    assert C.state_file.read_text() == "{not json"


@pytest.mark.req("REQ-749")
def test_req749_rewrite_state_alias_is_public_function():
    assert statelock._rewrite_state is statelock.rewrite_state
