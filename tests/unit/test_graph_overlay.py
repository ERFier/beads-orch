"""Pure loop, path and queue overlays (REQ-434, REQ-435, REQ-438)."""

from __future__ import annotations

import pytest

from beads_orch.config import Config
from beads_orch.flow import Candidate
from beads_orch.flowdef import build, validate
from beads_orch.graph import instance, loops_of, path_of, queue_positions


@pytest.fixture
def document(tmp_path):
    config = tmp_path / "orch.toml"
    config.write_text(
        "[workspace]\nsystem_repo='app'\n[repos.app]\npath='app'\nbase_branch='develop'\n"
        "[repos.app.pipeline]\nsteps=['propose']\n"
        "[roles.propose]\nkind='work'\nlevel='repo'\ntool='t'\n",
        encoding="utf-8",
    )
    cfg = Config().load(config)
    # The helper accepts node sequences directly; exercise repeated step names too.
    cfg.pipelines["app"]["steps"] = ["propose", "propose"]
    return build(cfg, "app")


def row(tid="app-3", **fields):
    return dict(id=tid, title="Example", status="open", labels=[], **fields)


def checked_instance(document, r, *, db="app", kind="ticket", **overlays):
    result = instance(db, r, kind, "ticket:start")
    result.update({name: value for name, value in overlays.items() if value is not None})
    document["instances"] = [result]
    assert validate(document) == []
    return result


def path(document, lines, *, r=None, kind="ticket", spec_key=None):
    steps = {
        f"{level['level']}:{node['id']}" for level in document["levels"] for node in level["nodes"]
    }
    pipeline = next(level for level in document["levels"] if level["level"] == "pipeline")
    r = row() if r is None else r
    result = path_of(
        "app",
        r,
        kind,
        iter(lines),
        steps=steps,
        spec_key=spec_key,
        pipeline_nodes=[node["id"] for node in pipeline["nodes"]],
    )
    checked_instance(document, r, kind=kind, path=result)
    return result


def line(**fields):
    return {
        "type": "agent",
        "ticket": "app-3",
        "repo": "app",
        "kind": "work",
        "start": "2026-10-31T01:00:00Z",
        "end": "2026-10-31T01:02:00Z",
        "duration_s": 120,
        "status": "done",
        **fields,
    }


def test_req434_sendback_count(document):
    r = row(metadata={"orch": {"v": 1, "sendbacks": 2, "attempts": 1}})
    counts = loops_of(r, {"attempts": 0})
    assert counts == {"attempts": 1, "review-rounds": 0, "sendbacks": 2, "replans": 0}
    checked_instance(document, r, loops=counts)


@pytest.mark.parametrize(
    ("metadata", "local", "expected"),
    [
        ({"v": 1, "attempts": 1}, {"attempts": 3, "review_rounds": 2}, (3, 2, 0, 0)),
        ({"v": 1, "review_rounds": 4}, None, (0, 4, 0, 0)),
        (None, {"attempts": 2, "replans": 1}, (2, 0, 0, 1)),
        ("not JSON", {"sendbacks": 2}, (0, 0, 2, 0)),
        ({"v": 9, "attempts": 8}, {"sendbacks": 2}, (0, 0, 2, 0)),
        (
            {"v": 1, "attempts": True, "review_rounds": -1, "sendbacks": "2"},
            {"attempts": False, "review_rounds": 2.5, "sendbacks": -3, "replans": 1},
            (0, 0, 0, 1),
        ),
    ],
)
def test_req434_checked_counter_maxima(document, metadata, local, expected):
    r = row(metadata={"orch": metadata})
    counts = loops_of(r, local)
    assert counts == dict(
        zip(("attempts", "review-rounds", "sendbacks", "replans"), expected, strict=True)
    )
    checked_instance(document, r, loops=counts)


def test_req434_path_from_journal(document):
    agent = line()
    gate = line(
        type="gate",
        scope="attempt",
        start="2026-10-31T01:02:00Z",
        end="2026-10-31T01:02:40Z",
        duration_s=40,
        status=None,
        outcome="passed",
    )
    assert path(document, [agent, gate]) == [
        dict(
            step=step,
            start=source["start"],
            end=source["end"],
            duration_s=source["duration_s"],
            outcome=outcome,
        )
        for source, step, outcome in (
            (agent, "ticket:implement", "done"),
            (gate, "ticket:attempt-gate", "passed"),
        )
    ]


def test_req434_no_data(document):
    r = row()
    counts = loops_of(r, None)
    measured = path(document, [])
    assert counts is None and measured is None
    result = checked_instance(document, r, loops=counts, path=measured)
    assert "loops" not in result and "path" not in result


@pytest.mark.parametrize(
    ("fields", "step"),
    [
        ({"kind": "review"}, "ticket:review"),
        ({"kind": "replan"}, "ticket:replan"),
        ({"kind": "plan"}, "change:plan"),
        ({"kind": "openspec-archive"}, "ticket:implement"),
        ({"type": "gate", "scope": "integration"}, "ticket:merge"),
        ({"type": "gate", "scope": "full"}, "ticket:merge"),
        ({"type": "gate", "stage": "attempt"}, "ticket:attempt-gate"),
    ],
)
def test_req434_journal_step_mapping(document, fields, step):
    result = path(document, [line(**fields)])
    assert result is not None and [record["step"] for record in result] == [step]


@pytest.mark.parametrize(
    "fields",
    [
        {"repo": "other"},
        {"ticket": "app-4"},
        {"type": "unknown"},
        {"kind": []},
        {"type": "gate", "scope": "unknown"},
        {"start": None},
        {"end": 123},
        {"status": None, "outcome": []},
        {"duration_s": True},
        {"duration_s": -1},
        {"duration_s": "120"},
        {"duration_s": float("nan")},
        {"duration_s": float("inf")},
    ],
)
def test_req434_unusable_journal_line(document, fields):
    assert path(document, [line(**fields)]) is None


@pytest.mark.parametrize(
    ("kind", "spec_key", "fields", "expected"),
    [
        ("change", "app:openspec/changes/x", {}, "pipeline:1-propose"),
        ("ticket", "app:openspec/changes/x", {}, None),
        ("change", None, {}, None),
        ("change", "app:openspec/changes/y", {}, None),
        ("change", "app:openspec/changes/x", {"step": "missing"}, None),
        ("change", "app:openspec/changes/x", {"step": []}, None),
        ("change", "app:openspec/changes/x", {"repo": "other"}, None),
    ],
)
def test_req434_pipeline_path(document, kind, spec_key, fields, expected):
    source = line(type="pipeline", change="app:openspec/changes/x", step="propose")
    source.update(fields)
    result = path(document, [source], kind=kind, spec_key=spec_key)
    assert ([record["step"] for record in result] if result else None) == (
        [expected] if expected else None
    )


def test_req434_step_outside_document(document):
    assert (
        path_of("app", row(), "ticket", [line()], steps=set(), spec_key=None, pipeline_nodes=[])
        is None
    )


def test_req435_same_order_as_orch_queue(document):
    # REQ-300 proves dispatch ordering; consume its expedited-before-plain pairs in process.
    expedited, plain, other = row("app-5"), row("app-3"), row("other-1")
    pairs = [
        ("app", Candidate("app", expedited, "worker", "work", 1, None)),
        ("app", Candidate("app", plain, "worker", "work", 0, None)),
        ("other", Candidate("other", other, "worker", "work", 0, None)),
    ]
    positions = queue_positions(iter(pairs))
    assert positions == {"app:app-5": 1, "app:app-3": 2, "other:other-1": 3}
    for db, candidate in pairs:
        checked_instance(
            document,
            candidate.issue,
            db=db,
            queue=positions[f"{db}:{candidate.issue['id']}"],
        )
    absent = checked_instance(document, row("app-9"), queue=positions.get("app:app-9"))
    assert "queue" not in absent
