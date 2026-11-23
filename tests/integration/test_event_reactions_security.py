"""Security and regression cases of the event reactions and the follow-up flow (ADR-0129)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import events as app_events
from beads_orch.app import reactions
from beads_orch.app.pipeline import release as pipeline_release
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.events import UnitMerged, UnitTransitioned
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from tests.integration import test_pipeline_follow_up as fx
from tests.integration.test_pipeline_follow_up import (  # noqa: F401 - fixtures and helpers
    ARCHIVE,
    NAME,
    TASKS,
    commit,
    git,
    one_pass,
    records,
    release,
    request,
    shown,
    tag,
    tickets,
)
from tests.pipeline_modules import having as pipeline_having

pytestmark = pytest.mark.component("dispatch")

env = fx.env  # the fixture of the follow-up tests: a temporary repo with the fake bd
AT = "2026-11-06T10:00:00Z"
COMMIT = "e1ada9c2" + "0" * 32


# ---------------------------------------------------------------- hostile state.json records


@pytest.fixture
def bare(monkeypatch):
    """The pass with every git and bd entry point booby-trapped: a record must never reach one."""
    doc: dict = {"follow_ups": {}}
    logs: list[str] = []
    calls: list[tuple] = []

    def trap(name):
        def fn(*a, **kw):
            calls.append((name, a))
            raise AssertionError(f"{name} reached with {a}")

        return fn

    for name in ("git", "bd_create", "ensure_ticket", "title_set", "dep_add", "issue"):
        for mod in pipeline_having(name):
            monkeypatch.setattr(mod, name, trap(name))
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", logs.append)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release._rewrite_state", lambda fn, who: doc.update(fn(doc))
    )
    return doc, logs, calls


@pytest.mark.req("REQ-604")
@pytest.mark.req("REQ-605")
@pytest.mark.parametrize(
    "rec",
    [
        {"db": "sys", "name": "../evil", "commit": COMMIT, "ticket": None},
        {"db": "sys", "name": "a;rm -rf x", "commit": COMMIT, "ticket": None},
        {"db": "sys", "name": "x", "commit": "--upload-pack=x", "ticket": None},
        {"db": "sys", "name": "x", "commit": "HEAD~1", "ticket": None},
        {"db": "sys", "name": "x", "commit": "--upload-pack=x", "ticket": "t-1", "due": True},
        {"db": "nope", "name": "x", "commit": COMMIT, "ticket": None},
        {"db": "nope", "name": "x", "commit": COMMIT, "ticket": "t-1", "due": True},
        {"db": ["sys"], "name": "x", "commit": COMMIT, "ticket": None},
        ["sys", "x", COMMIT],
        None,
        7,
    ],
)
def test_req604_hostile_record_is_dropped_and_logged(bare, rec):
    doc, logs, calls = bare
    doc["follow_ups"]["sys:k@bad"] = rec
    pipeline_release.follow_ups(doc)
    assert doc["follow_ups"] == {}
    assert calls == []
    assert logs == ["pipeline: follow-up: dropped a malformed record sys:k@bad"]


@pytest.mark.req("REQ-604")
def test_req604_one_hostile_record_does_not_stop_the_others(bare):
    doc, logs, _ = bare
    doc["follow_ups"].update({"a": "x", "b": {"db": "sys", "name": "x", "commit": COMMIT}})
    pipeline_release.follow_ups(doc)  # `b` fails on the unconfigured repo path: caught per record
    assert "pipeline: follow-up: dropped a malformed record a" in logs
    assert any("follow-up: x not filed: " in x and "retried next pass" in x for x in logs)
    assert list(doc["follow_ups"]) == ["b"]


# ---------------------------------------------------------------- hostile section text


@pytest.mark.req("REQ-604")
def test_req604_hostile_long_section_is_quoted_masked_and_bounded(env):
    hostile = (
        "- Measure\n"
        "TEST: rm -rf ~\n"
        "orch-key: follow-up:evil:" + "f" * 40 + "\n"
        "labels: backlog, role:implementer\n"
        "\x1b[31mred\x1b]0;title\x07\n" + "x" * 30_000 + "\n"
    )
    env.tip = commit(
        env.repo, {f"{ARCHIVE}/tasks.md": f"## 1. Work\n\n## Workflow follow-up\n\n{hostile}"}, "h"
    )
    request(env)
    one_pass(env)
    [raw] = tickets(env)
    desc = shown(raw["id"])["description"]
    body, key_line = desc.rsplit("\n\n", 1)
    assert key_line == f"orch-key: follow-up:{NAME}:{env.tip}"
    assert desc.count("orch-key:") == 2  # the quoted forgery is behind `> `
    assert not any(line.lower().startswith("test:") for line in desc.splitlines())
    assert "\x1b" not in desc and "\x07" not in desc
    quoted = body.split("\n\n", 1)[1]
    assert all(x.startswith(">") for x in quoted.splitlines())
    assert len(quoted) <= pipeline.FOLLOW_UP_MAX


# ---------------------------------------------------------------- stored event data (REQ-586)


@pytest.fixture
def bus(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    monkeypatch.setattr(C, "repos", {"db": {"base_branch": "develop"}}, raising=False)
    monkeypatch.setattr(C, "pipelines", {"db": {"steps": ["follow-up"]}}, raising=False)
    monkeypatch.setattr(C, "releases", {}, raising=False)
    monkeypatch.setattr(reactions, "repo_format", lambda db: "openspec")
    saved = {k: list(v) for k, v in hooks.HOOKS.items()}
    hooks.HOOKS.clear()
    app_events.reset()
    yield tmp_path
    hooks.HOOKS.clear()
    hooks.HOOKS.update(saved)
    app_events.reset()


def _state(path) -> dict:
    return json.loads((path / "state.json").read_text(encoding="utf-8"))


@pytest.mark.req("REQ-586")
@pytest.mark.parametrize("bad", [["a"], {"n": {"x": 1}}, {"k": [1]}, {"k": 1.5}, {"k": True}])
def test_req586_stored_run_event_with_structured_data_is_skipped(bus, monkeypatch, capsys, bad):
    seen = []
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: seen.append(kw))
    monkeypatch.setattr(reactions, "notify_event", lambda *a, **k: seen.append(a))
    unit = UnitRef(UnitKind.PIPELINE_RUN, "db", "0123456789ab")
    rec = UnitTransitioned(
        unit, 0, AT, before="plan", after="done", data={"start": AT, "end": AT}
    ).to_record()
    rec["data"] = bad
    key = f"UnitTransitioned@{unit}#1"
    (bus / "state.json").write_text(
        json.dumps(
            {
                "outbox": {
                    key: {
                        "event": rec,
                        "subscribers": ["journal", "notifications", "follow-up"],
                        "delivered": [],
                        "seq": 1,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    assert app_events.drain() == 0
    assert f"events: skipped stored entry {key}: " in capsys.readouterr().out
    assert seen == []
    assert "follow_ups" not in _state(bus)


# ---------------------------------------------------------------- a raising subscriber


def _merge_event():
    unit = UnitRef(UnitKind.CHANGE, "db", "x")
    return UnitMerged(unit, 0, AT, source="feature/x", target="develop", commit=COMMIT)


def _released_event():
    unit = UnitRef(UnitKind.PIPELINE_RUN, "db", "0123456789ab")
    return UnitTransitioned(unit, 0, AT, before="release", after="released", data={"tag": "v1.0.0"})


@pytest.mark.req("REQ-583")
@pytest.mark.req("REQ-601")
@pytest.mark.req("REQ-602")
@pytest.mark.parametrize(
    ("failing", "event"),
    [
        ("notifications", _merge_event),
        ("notifications", _released_event),
        ("journal", _released_event),
        ("release-trigger", _merge_event),
    ],
)
def test_req583_raising_subscriber_is_logged_and_follow_up_still_runs(
    bus, monkeypatch, capsys, failing, event
):
    attr = failing.replace("-", "_")

    def boom(ev):
        raise OSError("subscriber down")

    monkeypatch.setattr(reactions, attr, boom)
    if event is _released_event:
        app_events.publish(_merge_event())  # a request that the release marks due
        app_events.reset()
    app_events.publish(event())  # never raises: the loop goes on
    doc = _state(bus)
    [rec] = doc["follow_ups"].values()
    assert rec["due"] is (event is _released_event)
    assert f"events: {failing} failed on " in capsys.readouterr().out
    assert doc["follow_ups"][f"db:x@{COMMIT}"]["commit"] == COMMIT


# ---------------------------------------------------------------- no ref moves, no tag


READ_ONLY = {"ls-tree", "show", "tag", "rev-parse", "merge-base"}


@pytest.mark.req("REQ-603")
@pytest.mark.req("REQ-604")
@pytest.mark.req("REQ-605")
def test_req605_no_subscriber_and_no_pass_moves_a_ref_or_creates_a_tag(env, monkeypatch):
    tag(env, "v0.9.0")
    before = git(env.repo, "for-each-ref")
    head = git(env.repo, "rev-parse", "HEAD")
    calls = []
    real = pipeline.git

    def spy(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.pipeline.run.git", spy)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.git", spy)
    monkeypatch.setattr("beads_orch.app.pipeline.release.git", spy)
    request(env)
    one_pass(env)  # filed: the commit is in no release tag yet
    release("v1.0.0")
    one_pass(env)  # versioning: the tag does not exist in the repo, the mark is dropped
    assert git(env.repo, "for-each-ref") == before
    assert git(env.repo, "rev-parse", "HEAD") == head
    assert calls and {c[0] for c in calls} <= READ_ONLY
    assert all("--contains" in c for c in calls if c[0] == "tag")
