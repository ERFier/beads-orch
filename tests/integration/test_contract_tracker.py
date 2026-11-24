"""One behavioural contract for the Beads adapter and its process-free stand-in."""

from __future__ import annotations

import inspect
import json
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import pytest

from beads_orch.adapters.beads import BeadsTracker, tracker
from beads_orch.platform.config import C
from beads_orch.ports.tracker import Issue, Tracker
from tests.fakes.tracker import MemoryTracker

pytestmark = [pytest.mark.contract("tracker"), pytest.mark.component("tracker")]


@pytest.fixture(params=["beads", "memory"])
def port(request, monkeypatch, tmp_path):
    log = tmp_path / "bd.log"
    log.write_text("")
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    if request.param == "beads":
        # The native fake ignores update --parent and list --limit.
        monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
        ws = request.getfixturevalue("workspace")()
        C.__init__()
        C.load(ws.sys / "orch.toml")
        ws.bd("csaf-toolkit", "remember", "Stored text; $(literal)", "--key", "hint")
        result = tracker("csaf-toolkit")
    else:
        result = MemoryTracker()
        result.memory["hint"] = "Stored text; $(literal)"
    log.write_text("")
    yield result
    if request.param == "memory":
        assert log.read_text() == ""


def ids(rows):
    return {row["id"] for row in rows}


def ready_contract(port: Tracker):
    a = port.create("a", "")
    b = port.create("b", "")
    assert port.add_dependency(a, b, "blocks")
    assert b in ids(port.ready())
    assert a not in ids(port.ready())
    port.close(b, "Finished")
    assert a in ids(port.ready())
    assert b not in ids(port.ready())


def test_req593_create_and_read_back(port: Tracker):
    issue_id = port.create(
        "T", "Description", type="bug", labels=["role:coder"], priority=1, metadata={"key": "value"}
    )
    row = port.get(issue_id)
    assert row["title"] == "T"
    assert row["description"] == "Description"
    assert "role:coder" in row["labels"]
    assert row["priority"] == 1
    assert row["status"] == "open"
    assert row["issue_type"] == "bug"
    assert row["metadata"]["key"] == "value"
    child = port.create("Child", "", parent=issue_id)
    assert child.startswith(issue_id + ".")


def test_req593_ready_excludes_blocked(port: Tracker):
    ready_contract(port)


def test_req593_claim_held_by_another(port: Tracker):
    issue_id = port.create("T", "")
    port.set_assignee(issue_id, "another")
    port.set_status(issue_id, "in_progress")
    assert port.claim(issue_id) == "another"
    assert port.get(issue_id)["assignee"] == "another"


def test_req593_set_status(port: Tracker):
    issue_id = port.create("T", "")
    assert port.claim(issue_id) is None
    assert port.get(issue_id)["status"] == "in_progress"
    port.set_status(issue_id, "open")
    assert port.get(issue_id)["status"] == "open"
    assert port.get(issue_id)["assignee"] == ""


def test_req593_reopen(port: Tracker):
    issue_id = port.create("T", "")
    port.close(issue_id, "Done")
    assert port.get(issue_id)["status"] == "closed"
    assert port.get(issue_id)["close_reason"] == "Done"
    port.reopen(issue_id)
    assert port.get(issue_id)["status"] == "open"


def test_req593_set_assignee(port: Tracker):
    issue_id = port.create("T", "")
    port.set_assignee(issue_id, "person")
    assert port.get(issue_id)["assignee"] == "person"
    port.set_assignee(issue_id, "")
    assert port.get(issue_id)["assignee"] == ""


def test_req593_labels(port: Tracker):
    issue_id = port.create("T", "")
    port.add_label(issue_id, "role:coder")
    port.add_label(issue_id, "role:coder")
    assert port.get(issue_id)["labels"] == ["role:coder"]
    port.remove_label(issue_id, "role:coder")
    assert port.get(issue_id)["labels"] == []


def test_req594_remove_label_check_raises_on_missing_issue(port: Tracker):
    port.remove_label("nope-1", "x")
    with pytest.raises(subprocess.CalledProcessError):
        port.remove_label("nope-1", "x", check=True)


def test_req593_metadata(port: Tracker):
    issue_id = port.create("T", "")
    port.set_metadata(issue_id, "key", "text; $(literal)")
    assert port.get(issue_id)["metadata"]["key"] == "text; $(literal)"
    port.unset_metadata(issue_id, "key")
    assert "key" not in (port.get(issue_id).get("metadata") or {})


def test_req593_comment(port: Tracker):
    issue_id = port.create("T", "")
    text = 'Comment "quoted"; $(literal)'
    port.comment(issue_id, text)
    assert port.get(issue_id)["comments"][-1]["text"] == text


def test_req593_notes(port: Tracker):
    issue_id = port.create("T", "")
    port.append_notes(issue_id, "First")
    port.append_notes(issue_id, "Second")
    assert port.get(issue_id)["notes"] == "First\nSecond"


def test_req593_title(port: Tracker):
    issue_id = port.create("T", "")
    port.set_title(issue_id, "New", "Explanation")
    assert port.get(issue_id)["title"] == "New"
    assert port.get(issue_id)["notes"] == "Explanation"


def test_req593_priority(port: Tracker):
    issue_id = port.create("T", "")
    port.set_priority(issue_id, 0)
    assert port.get(issue_id)["priority"] == 0


def test_req593_parent(port: Tracker):
    issue_id = port.create("T", "")
    parent = port.create("Parent", "", type="epic")
    port.set_parent(issue_id, parent)
    assert port.get(issue_id)["parent"] == parent
    assert port.get(issue_id)["id"] == issue_id


def test_req593_add_dependency(port: Tracker):
    a = port.create("a", "")
    b = port.create("b", "")
    assert port.add_dependency(a, b, "related")
    assert any(
        dep["id"] == b and dep["dependency_type"] == "related"
        for dep in port.get(a)["dependencies"]
    )
    assert a in ids(port.ready())


def test_req593_get_many(port: Tracker):
    a = port.create("a", "")
    b = port.create("b", "")
    assert ids(port.get_many([a, b])) == {a, b}


def test_req593_open(port: Tracker):
    a = port.create("a", "")
    b = port.create("b", "")
    port.close(b, "Done")
    assert ids(port.open()) == {a}


def test_req593_all(port: Tracker):
    a = port.create("a", "", labels=["chosen"])
    b = port.create("b", "")
    port.close(a, "Done")
    assert ids(port.all()) == {a, b}
    assert ids(port.all(label="chosen")) == {a}
    assert len(port.all(limit=1)) == 1
    assert ids(port.all(include_closed=False, limit=1, check=False)) == {b}


def test_req593_memories(port: Tracker):
    assert port.memories() == {"hint": "Stored text; $(literal)"}


def assert_signatures(implementation, protocol):
    for name, method in vars(protocol).items():
        if not name.startswith("_") and callable(method):
            actual = inspect.signature(getattr(type(implementation), name))
            assert actual == inspect.signature(method), name


def test_req597_signature_drift(port: Tracker):
    assert isinstance(port, Tracker)
    assert_signatures(port, Tracker)

    class ExtraParameter(Protocol):
        def ready(self, extra: str) -> Sequence[Issue]: ...

    with pytest.raises(AssertionError, match="ready"):
        assert_signatures(port, ExtraParameter)


def test_req597_fake_starts_no_process(port: Tracker, monkeypatch):
    if isinstance(port, BeadsTracker):
        # This parameter is allowed to start the fake bd process.
        assert port.create("T", "")
        return

    def forbidden(*args, **kwargs):
        pytest.fail("MemoryTracker started a process")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    ready_contract(port)
    assert port.memories()["hint"] == "Stored text; $(literal)"


def test_req598_fake_behaves_differently(port: Tracker):
    if isinstance(port, BeadsTracker):
        ready_contract(port)
        return

    class BrokenTracker(MemoryTracker):
        def ready(self) -> Sequence[Issue]:
            return self.open()

    with pytest.raises(AssertionError):
        ready_contract(BrokenTracker())


HOSTILE = [
    "-dash start",
    "semi; touch pwned",
    "line one\nline two",
    "esc \x1b[31mred",
    "bidi ‮evil",
]


def logged_argvs():
    path = os.environ["FAKE_BD_LOG"]
    return [json.loads(x)["argv"] for x in Path(path).read_text().splitlines() if x]


@pytest.mark.parametrize("text", HOSTILE, ids=["dash", "semicolon", "newline", "esc", "bidi"])
def test_req593_untrusted_text_round_trips_as_data(port: Tracker, text):
    issue_id = port.create(text, "d", labels=[])
    port.add_label(issue_id, text)
    port.comment(issue_id, text)
    row = port.get(issue_id)
    assert row["title"] == text
    assert text in row["labels"]
    assert row["comments"][-1]["text"] == text
    if isinstance(port, BeadsTracker):
        argvs = logged_argvs()
        create = next(a for a in argvs if a[0] == "create")
        assert create[1] == text
        assert ["label", "add", issue_id, text] in argvs
        assert ["comments", "add", issue_id, text] in argvs


@pytest.mark.parametrize("name", ["--all", "--force"])
def test_req594_flag_like_label_is_a_separate_argument(port: Tracker, name):
    issue_id = port.create("T", "")
    if isinstance(port, BeadsTracker):
        Path(os.environ["FAKE_BD_LOG"]).write_text("")
    port.add_label(issue_id, name)
    port.remove_label(issue_id, name)
    port.remove_label(name, "x")  # an id of this form: tolerated, no exception
    if isinstance(port, BeadsTracker):
        assert logged_argvs() == [
            ["label", "add", issue_id, name],
            ["label", "remove", issue_id, name],
            ["label", "remove", name, "x"],
        ]


def test_req594_check_false_sites_tolerate_a_failing_bd(workspace, monkeypatch, tmp_path):
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    adapter = tracker("csaf-toolkit")
    monkeypatch.setenv("FAKE_BD_FAIL", "memories")
    assert adapter.memories() == {}
    monkeypatch.setenv("FAKE_BD_FAIL", "list --limit 1")
    assert adapter.list_probe() is None
    monkeypatch.setenv("FAKE_BD_FAIL", "update")
    adapter.recover_claim("nope-1")
    adapter.remove_label("nope-1", "x")


def test_req597_memory_claim_by_same_agent_and_self_dependency():
    fake = MemoryTracker()
    a = fake.create("a", "")
    assert fake.claim(a) is None
    assert fake.claim(a) is None  # held by this same actor: no refusal
    assert fake.get(a)["assignee"] == fake.actor
    assert fake.get(a)["status"] == "in_progress"
    assert fake.add_dependency(a, a, "blocks") is True
    assert a not in ids(fake.ready())


def test_req597_add_dependency_self_and_missing_blocker(port: Tracker):
    a = port.create("a", "")
    assert port.add_dependency(a, a, "blocks") is True
    assert port.add_dependency(a, "nope-9", "blocks") is True


def test_req597_add_dependency_missing_blocked(port: Tracker, request):
    if isinstance(port, MemoryTracker):
        request.applymarker(
            pytest.mark.xfail(
                strict=True,
                reason="MemoryTracker.add_dependency raises KeyError for an unknown blocked id; "
                "BeadsTracker returns False (a typed dep never raises)",
            )
        )
    a = port.create("a", "")
    assert port.add_dependency("nope-9", a, "blocks") is False
