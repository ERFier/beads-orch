"""REQ-392: `state.take_remote_run` counts a day's remote runs and ignores malformed state."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.platform import statelock
from beads_orch.platform.config import C

REMOTE = "fake-remote"


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _write_state(data) -> None:
    C.state_file.parent.mkdir(parents=True, exist_ok=True)
    C.state_file.write_text(json.dumps(data))


def _runs() -> dict:
    return json.loads(C.state_file.read_text())["remote_runs"]


@pytest.mark.req("REQ-392")
@pytest.mark.parametrize(
    "entry",
    [
        "not a dict",
        {"day": _today(), "count": True},
        {"day": _today(), "count": "5"},
        {"day": _today(), "count": -3},
        {"day": _today(), "count": 2.5},
        {"day": "not a date", "count": 99},
        {"day": "2001-01-01", "count": 99},
        {"count": 99},
    ],
)
def test_req392_malformed_remote_runs_count_zero(data, entry):
    _write_state({"remote_runs": {"db": {REMOTE: entry}}})
    assert statelock.take_remote_run("db", REMOTE, 1, _today()) is True
    assert _runs() == {"db": {REMOTE: {"day": _today(), "count": 1}}}


@pytest.mark.req("REQ-392")
@pytest.mark.parametrize("shape", [[], "x", 7, None])
def test_req392_remote_runs_not_a_dict_is_rewritten(data, shape):
    _write_state({"remote_runs": shape, "other": 1})
    assert statelock.take_remote_run("db", REMOTE, 1, _today()) is True
    assert _runs() == {"db": {REMOTE: {"day": _today(), "count": 1}}}
    assert json.loads(C.state_file.read_text())["other"] == 1


@pytest.mark.req("REQ-392")
def test_req392_day_rollover_and_pruning(data):
    yesterday = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%d")
    _write_state(
        {
            "remote_runs": {
                "db": {REMOTE: {"day": yesterday, "count": 1}, "b": {"day": _today(), "count": 4}},
                "old": {REMOTE: {"day": yesterday, "count": 9}},
                "junk": "x",
            }
        }
    )
    assert statelock.take_remote_run("db", REMOTE, 1, _today()) is True  # the new day resets
    assert statelock.take_remote_run("db", REMOTE, 1, _today()) is False  # at the cap again
    assert _runs() == {
        "db": {REMOTE: {"day": _today(), "count": 1}, "b": {"day": _today(), "count": 4}}
    }
