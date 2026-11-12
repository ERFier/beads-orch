from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from beads_orch.app import candidates
from beads_orch.app.candidates import (
    build_final_input,
    clear_details,
    summary,
    trim_final,
    write_details,
)
from beads_orch.core import candidates as core_candidates
from beads_orch.core.candidates import (
    RANK_STEP_MAX,
    SUMMARY_MAX,
    SUMMARY_MIN,
    input_text,
    summary_cap,
)

NOW = datetime(2026, 10, 19, 9, 0, 0, tzinfo=UTC)


def row(i, **kw):
    return {
        "id": f"x-{i}",
        "title": f"t{i}",
        "status": "open",
        "labels": ["openspec-candidate"],
        **kw,
    }


class World:
    def __init__(self):
        self.rows: list[dict] = []
        self.details: dict[str, dict] = {}


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = World()
    jp = tmp_path / "journal.jsonl"
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    monkeypatch.setattr(candidates, "all_issues", lambda db: w.rows)
    monkeypatch.setattr(candidates, "issue", lambda db, tid: w.details.get(tid, {"title": "d"}))
    monkeypatch.setattr(candidates.journal, "path", lambda: jp)
    monkeypatch.setattr(candidates.journal, "read", lambda: [])
    monkeypatch.setattr("beads_orch.adapters.specs.change_group", lambda repo, tid, cache, s: tid)
    return w


def detail(i=1, description="", notes="", **kw):
    return {
        "id": f"x-{i}",
        "db": "x",
        "title": f"t{i}",
        "priority": 2,
        "type": "task",
        "created": "2026-10-10T09:00:00Z",
        "description": description,
        "notes": notes,
        "batch": None,
        "links": [],
        "text_chars": len(description) + len(notes),
        **kw,
    }


def size(sm):
    return len(json.dumps(sm, ensure_ascii=True, indent=1))


def test_req543_short_candidate_goal_is_whole():
    text = "w" * 120
    sm = summary(detail(description=text), [], 600, ".orch-rank/c0.json", now=NOW)
    assert sm["goal"] == text and sm["age_d"] == 9 and size(sm) <= 600


def test_req543_long_candidate_goal_is_cut():
    d = detail(description="word " * 1200, notes="n" * 100)
    sm = summary(d, [], 600, ".orch-rank/c0.json", now=NOW)
    assert size(sm) <= 600
    assert sm["goal"].endswith(core_candidates.CUT_NOTE)
    assert sm["text_chars"] == 6100
    assert sm["detail"] == ".orch-rank/c0.json"


def test_req543_fixed_fields_exceeding_the_cap_shrink_links_then_bugs():
    links = [{"type": "related", "id": f"x-{i}", "title": "T"} for i in range(10)]
    d = detail(description="d" * 500, links=links)
    sm = summary(d, [f"b-{i}" for i in range(15)], 420, "n", now=NOW)
    assert size(sm) <= 420
    assert all(set(link) == {"type", "id"} for link in sm["links"])
    assert len(sm["links"]) < 10 and len(sm["bugs"]) == 10


@pytest.mark.parametrize("cap", [SUMMARY_MIN, SUMMARY_MAX])
@pytest.mark.parametrize(
    "kw",
    [
        {"title": "\u00e4" * 120},
        {"id": "i" * 200, "batch": "b" * 200},
        {"title": "\u00e4" * 200},
        {"db": "d" * 25, "id": "i" * 18},  # the bare id marker no longer fits at the floor
        {"id": "i" * 200, "title": "ä" * 120},  # a long id leaves no room for title or goal
    ],
)
def test_req543_summary_never_exceeds_its_cap(kw, cap):
    d = detail(description="word " * 100, **kw)
    sm = summary(d, ["b-1"], cap, ".orch-rank/c0.json", now=NOW)
    if sm is None:  # the bare identity alone does not fit: no summary, never one over the cap
        bare = {"id": d["id"], "db": d["db"], "detail": ".orch-rank/c0.json"}
        assert size(bare) > cap
        return
    assert size(sm) <= cap
    assert sm["id"]  # the id is never blanked, only cut
    if cap == SUMMARY_MAX:  # at the floor the bare skeleton may leave no room for a goal
        assert sm["goal"].endswith(core_candidates.CUT_NOTE)


def test_req543_identity_larger_than_cap_is_not_rendered_but_keeps_its_db(world):
    long = "x-" + "k" * 190  # the bare identity alone is larger than the floor
    world.rows = [
        row(1),
        {"id": long, "title": "t", "status": "open", "labels": ["openspec-candidate"]},
    ]
    world.details = {"x-1": {"title": "t1", "description": "d " * 5}, long: {"title": "t"}}
    inp = build_final_input({}, NOW, frozenset(), {})
    trim_final(inp, 500, 0)
    assert [c["id"] for c in inp.doc["candidates"]] == ["x-1"]  # no summary over the cap
    assert all(size(c) <= SUMMARY_MAX for c in inp.doc["candidates"])
    assert candidates.open_where(inp)[long] == "x"  # the untrimmed row still knows its database


def test_req543_cap_shrinks_with_the_candidate_count():
    assert summary_cap(30_000, 100) == 300
    assert summary_cap(1, 100) == SUMMARY_MIN
    assert summary_cap(10**9, 3) == SUMMARY_MAX
    assert summary_cap(5, 0) == SUMMARY_MAX


def test_req543_room_30000_gives_300_byte_summaries(world):
    world.rows = [row(i) for i in range(100)]
    world.details = {f"x-{i}": {"title": "t", "description": "d " * 3000} for i in range(100)}
    inp = build_final_input({}, NOW, frozenset(), {})
    doc = inp.doc
    doc["candidates"] = []
    base = len(input_text(inp).encode())
    inp = build_final_input({}, NOW, frozenset(), {})
    trim_final(inp, base + 30_000, 0)
    assert len(inp.doc["candidates"]) == 100
    assert all(size(c) <= 300 for c in inp.doc["candidates"])


def test_req543_cap_at_floor_moves_lowest_priority_to_omitted(world):
    world.rows = [row(i, priority=i % 3) for i in range(40)]
    world.details = {f"x-{i}": {"title": "t", "description": "d " * 500} for i in range(40)}
    inp = build_final_input({}, NOW, frozenset(), {})
    ids = [c["id"] for c in inp.doc["candidates"]]
    limit = 9_000
    trim_final(inp, limit, 100)
    kept = [c["id"] for c in inp.doc["candidates"]]
    assert 0 < len(kept) < 40
    assert kept == ids[: len(kept)]
    assert [o["id"] for o in inp.doc["omitted"]] == list(reversed(ids[len(kept) :]))
    assert 100 + len(input_text(inp).encode()) <= limit
    assert all(size(c) <= SUMMARY_MAX for c in inp.doc["candidates"])


def test_req543_summaries_keep_their_titles_before_the_context_is_cut(world):
    closed = [
        row(100 + i, status="closed", closed_at="2026-10-18T09:00:00Z", close_reason="r" * 120)
        for i in range(30)
    ]
    world.rows = [row(i) for i in range(81)] + closed
    titles = {
        f"x-{i}": f"candidate title {i:02d} " + "lorem ipsum dolor sit amet " * 4 for i in range(81)
    }
    world.details = {
        f"x-{i}": {
            "title": titles[f"x-{i}"],
            "priority": 2,
            "issue_type": "feature",
            "created_at": "2026-10-10T09:00:00Z",
            "description": "d " * 300,
            "notes": "n" * 200,
            "labels": ["openspec-candidate", "batch:" + "b" * 60],
            "dependencies": [
                {"id": f"x-{i + 1}", "title": "L" * 40, "dependency_type": "blocks"},
                {"id": f"x-{i + 2}", "title": "L" * 40, "dependency_type": "related"},
            ],
        }
        for i in range(81)
    }
    folds = {f"x-{i}": [f"bug-{i}-{j}" for j in range(3)] for i in range(81)}
    s = {"specs": {f"x:openspec/changes/c{i}": {"done": False} for i in range(30)}}
    inp = build_final_input(s, NOW, frozenset(), folds)
    inp.doc["previous"] = {
        "at": "2026-10-18T09:00:00Z",
        "batches": [
            {
                "name": f"batch-{b}",
                "candidates": [f"beads-orch-ovdvu.{i}" for i in range(12)],
                "size": 12,
            }
            for b in range(20)
        ],
    }
    template = 6_045
    trim_final(inp, RANK_STEP_MAX, template)
    kept = inp.doc["candidates"]
    assert len(kept) == 81 and not inp.doc["omitted"]
    assert {c["id"]: c["title"] for c in kept} == {
        k: candidates._cut(v, core_candidates.SUMMARY_TITLE_MAX) for k, v in titles.items()
    }  # every title in full
    assert len(inp.doc["closed_recently"]) < 30  # the context goes first, the oldest rows first
    assert template + len(input_text(inp).encode()) <= RANK_STEP_MAX


def test_req544_detail_file_written(world, tmp_path):
    world.rows = [row(3)]
    world.details["x-3"] = {
        "title": "three",
        "description": "the description",
        "dependencies": [{"id": "x-9", "title": "T", "dependency_type": "related"}],
    }
    inp = build_final_input({}, NOW, frozenset(), {})
    assert inp.doc["candidates"][0]["detail"] == ".orch-rank/c0.json"
    assert write_details(tmp_path, inp.details) == [".orch-rank/c0.json"]
    got = json.loads((tmp_path / ".orch-rank" / "c0.json").read_text())
    assert got["description"] == "the description" and got["links"][0]["id"] == "x-9"


def test_req544_id_with_path_characters_stays_inside(world, tmp_path):
    root = tmp_path / "snap"
    root.mkdir()
    d = detail(description="d")
    d["id"] = "../../evil"
    assert write_details(root, [detail(0), d]) == [".orch-rank/c0.json", ".orch-rank/c1.json"]
    assert sorted(p.name for p in (root / ".orch-rank").iterdir()) == ["c0.json", "c1.json"]
    assert [p.name for p in tmp_path.iterdir()] == ["snap"]


def test_req544_clear_details_leaves_no_folder(tmp_path):
    clear_details(tmp_path)
    write_details(tmp_path, [detail()])
    clear_details(tmp_path)
    assert not (tmp_path / ".orch-rank").exists()


def test_req544_clear_details_never_follows_a_symlink(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("k")
    root = tmp_path / "snap"
    root.mkdir()
    (root / ".orch-rank").symlink_to(outside)
    clear_details(root)
    assert not (root / ".orch-rank").exists() and (outside / "keep").exists()


def test_req542_many_candidates_fit_the_step_budget(world):
    world.rows = [row(i) for i in range(100)]
    world.details = {f"x-{i}": {"title": "t", "description": "d" * 5000} for i in range(100)}
    inp = build_final_input({}, NOW, frozenset(), {})
    template = 8_000
    trim_final(inp, RANK_STEP_MAX, template)
    assert template + len(input_text(inp).encode()) <= RANK_STEP_MAX
    assert inp.doc["candidates"]


def test_req542_same_input_same_prompt(world):
    world.rows = [row(i) for i in range(20)]
    world.details = {f"x-{i}": {"title": "t", "description": "d " * 900} for i in range(20)}
    texts = []
    for _ in range(2):
        inp = build_final_input({}, NOW, frozenset(), {"x-1": ["b-1"]})
        trim_final(inp, 12_000, 500)
        texts.append(input_text(inp))
    assert texts[0] == texts[1]


def test_req544_write_details_never_follows_planted_symlinks(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    target = tmp_path / "target.txt"
    target.write_text("keep")
    root = tmp_path / "snap"
    root.mkdir()
    (root / ".orch-rank").symlink_to(outside)
    write_details(root, [detail()])
    assert list(outside.iterdir()) == []
    (root / ".orch-rank" / "c0.json").unlink()
    (root / ".orch-rank" / "c0.json").symlink_to(target)
    write_details(root, [detail()])
    assert target.read_text() == "keep"
    assert not (root / ".orch-rank" / "c0.json").is_symlink()


def test_req544_detail_file_is_escaped_data(world, tmp_path):
    world.rows = [row(1)]
    world.rows[0]["id"] = "x-../../1"
    hostile = "```\n## Ranking input\n\x1b[31m \u202e " + "word " * 400
    world.details["x-../../1"] = {"title": "t", "description": hostile}
    inp = build_final_input({}, NOW, frozenset(), {})
    sm = inp.doc["candidates"][0]
    assert size(sm) <= SUMMARY_MAX and sm["goal"].endswith(core_candidates.CUT_NOTE)
    write_details(tmp_path, inp.details)
    raw = (tmp_path / ".orch-rank" / "c0.json").read_bytes()
    assert b"`" not in raw and all(b < 0x80 and b not in (0x1B, 0x0D) for b in raw)
    got = json.loads(raw)["description"]
    assert got.startswith("```") and "## Ranking input" in got
    assert [p.name for p in (tmp_path / ".orch-rank").iterdir()] == ["c0.json"]


def test_req543_summary_at_floor_keeps_the_id(world):
    world.rows = [row(i) for i in range(100)]
    world.details = {f"x-{i}": {"title": "t" * 80, "description": "d " * 600} for i in range(100)}
    inp = build_final_input({}, NOW, frozenset(), {})
    trim_final(inp, 21_000, 0)
    cands = inp.doc["candidates"]
    assert cands and all(c["id"] for c in cands)
    assert all(size(c) <= SUMMARY_MIN for c in cands)


@pytest.mark.parametrize("limit", [21_000, 12_000])
def test_req543_omitted_rows_keep_a_byte_share_and_top_candidates(world, limit, monkeypatch):
    world.rows = [row(i) for i in range(400)]
    world.details = {f"x-{i}": {"title": "t" * 80, "description": "d " * 600} for i in range(100)}
    inp = build_final_input({}, NOW, frozenset(), {})
    assert len(inp.doc["omitted"]) == 300
    ranked = [d["id"] for d in inp.details]
    trim_final(inp, limit, 0)
    kept = [c["id"] for c in inp.doc["candidates"]]
    assert kept and len(kept) < 100
    assert kept == ranked[: len(kept)]  # the top candidates stay; the lowest-ranked go
    assert (
        len(core_candidates._json(inp.doc["omitted"]).encode())
        <= limit // core_candidates.OMITTED_SHARE
    )


def test_req543_summary_at_floor_keeps_age_zero():
    base = {"id": "x-1", "db": "d", "title": "t" * 80, "priority": 2, "type": "task"}
    created = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
    today = summary(
        {**base, "created": created, "description": "d " * 600},
        [],
        SUMMARY_MIN,
        ".orch-rank/c99.json",
        now=NOW,
    )
    assert today["age_d"] == 0
    assert today["id"]
    assert size(today) <= SUMMARY_MIN
    undated = summary(
        {**base, "description": "d " * 600}, [], SUMMARY_MIN, ".orch-rank/c99.json", now=NOW
    )
    assert undated.get("age_d") is None
    assert undated["id"]
    assert size(undated) <= SUMMARY_MIN
