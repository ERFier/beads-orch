"""candidates.apply and auto_keys against the fake bd (ADR-0025 Decision 7)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import candidates
from beads_orch.app.candidates import apply, auto_keys
from beads_orch.core import candidates as core_candidates
from beads_orch.platform.config import C
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.ranking import ranking
from tests.fakes.vcs import merge_into as _vcs_merge_into
from tests.integration.test_candidates_cli import RANK_ROLE, _cand, _put, _run

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"
TID = "sys-41"
CAND = "openspec-candidate"


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    ws.log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(ws.log))
    return ws


def calls(ws):
    if not ws.log.exists():
        return []
    return [json.loads(x)["argv"] for x in ws.log.read_text().splitlines()]


def appended(ws):
    return [c[c.index("--append-notes") + 1] for c in calls(ws) if "--append-notes" in c]


def writes(ws):
    return [c for c in calls(ws) if c[0] not in ("show", "list")]


def mk(ws, title, labels=(CAND,), **kw):
    args = ["create", title, "-l", ",".join(labels)]
    for flag, val in kw.items():
        args += [flag, val]
    return ws.bd(DB, *args)["id"]


def state(ws, batches=(), hk=(), where=None, applied=()):
    ids = {i for b in batches for i in b["candidates"]}
    for p in hk:
        ids |= set(p["ids"]) | ({p["target"]} if p.get("target") else set())
    return {
        "candidates": {
            "v": 1,
            "ticket": TID,
            "at": "2026-10-19T09:00:00+00:00",
            "batches": [{"size": "S", "blocked_by": [], "reason": "r", **b} for b in batches],
            "housekeeping": [{"target": None, "parts": None, "reason": "why", **p} for p in hk],
            "where": where if where is not None else {i: DB for i in ids},
            "applied": list(applied),
        }
    }


def issue(ws, i):
    return ws.issues(DB)[i]


def test_req142_b_batch_replaces_old_label_and_adds_only_if_missing(env):
    a = mk(env, "a", (CAND, "batch:x"))
    b = mk(env, "b", (CAND, "batch:a"))
    s = state(env, [{"name": "a", "candidates": [a, b]}])
    assert apply(s, ["batch:a"], stale=False, path="accept") == [("batch:a", "applied")]
    assert sorted(issue(env, a)["labels"]) == ["batch:a", CAND]
    assert sorted(issue(env, b)["labels"]) == ["batch:a", CAND]
    adds = [c for c in calls(env) if c[:2] == ["label", "add"]]
    assert adds == [["label", "add", a, "batch:a"]]
    assert s["candidates"]["applied"] == ["batch:a"]


def test_stale_batch_label_removed_from_candidate_in_no_batch(env):
    a = mk(env, "a")
    old = mk(env, "old", (CAND, "batch:old"))
    held = mk(env, "held", (CAND, "batch:old", "role:implementer"))
    s = state(env, [{"name": "a", "candidates": [a]}])
    apply(s, ["batch:a"], stale=True, path="level 2")
    assert issue(env, old)["labels"] == [CAND]
    assert "batch:old" in issue(env, held)["labels"]
    s2 = state(env, [{"name": "a", "candidates": [a]}])
    older = mk(env, "older", (CAND, "batch:old"))
    apply(s2, [], stale=True, path="level 2")
    assert "batch:old" in issue(env, older)["labels"]


def test_link_close_and_reason_limit(env):
    a, b, c = mk(env, "a"), mk(env, "b"), mk(env, "c")
    hk = [
        {"type": "link", "ids": [a, b]},
        {"type": "close", "ids": [c], "target": a, "reason": "x" * 2000},
    ]
    s = state(env, hk=hk)
    got = apply(s, ["hk:0", "hk:1"], stale=False, path="accept")
    assert got == [("hk:0", "applied"), ("hk:1", "applied")]
    assert ["dep", "add", a, b, "--type", "related"] in calls(env)
    r = issue(env, c)["close_reason"]
    assert r.startswith("Covered by ") and f"candidate ranking {TID}" in r and len(r) <= 600
    assert issue(env, c)["status"] == "closed"
    assert auto_keys(ranking(s).ranking()) == ["hk:0"]


def test_auto_keys_lists_batches_then_links(env):
    a, b = mk(env, "a"), mk(env, "b")
    s = state(
        env,
        [{"name": "n1", "candidates": [a]}, {"name": "n2", "candidates": [b]}],
        [{"type": "close", "ids": [a], "target": b}, {"type": "link", "ids": [a, b]}],
    )
    assert auto_keys(ranking(s).ranking()) == ["batch:n1", "batch:n2", "hk:1"]


def test_req142_c_merge_appends_once_when_first_close_fails(env, monkeypatch):
    t, d = mk(env, "target"), mk(env, "dup", **{"-d": "body"})
    s = state(env, hk=[{"type": "merge", "ids": [d], "target": t}])
    monkeypatch.setenv("FAKE_BD_FAIL", f"close {d}")
    [(k, out)] = apply(s, ["hk:0"], stale=False, path="accept")
    assert out.startswith("failed") and s["candidates"]["applied"] == []
    monkeypatch.delenv("FAKE_BD_FAIL")
    assert apply(s, ["hk:0"], stale=False, path="accept") == [("hk:0", "applied")]
    notes = issue(env, t)["notes"]
    assert notes.count(f"Merged from {d} (candidate ranking {TID})") == 1
    assert "dup\n\nbody" in notes and issue(env, d)["status"] == "closed"
    assert issue(env, d)["close_reason"].startswith(f"Duplicate of {t} (candidate ranking")
    appends = [c for c in calls(env) if "--append-notes" in c]
    assert len(appends) == 1 and appended(env)[0].startswith("Merged from ")


def test_merge_caps_copied_text(env):
    t, d = mk(env, "target"), mk(env, "dup", **{"-d": "y" * 100_000})
    s = state(env, hk=[{"type": "merge", "ids": [d], "target": t}])
    apply(s, ["hk:0"], stale=False, path="accept")
    [text] = appended(env)
    assert text.startswith("Merged from ") and len(text) <= 60_000 + len(core_candidates.CUT_NOTE)
    assert text.endswith(core_candidates.CUT_NOTE)


def test_req142_d_split_twice_creates_parts_once(env, monkeypatch):
    o = mk(env, "orig", **{"-d": "desc"}, **{"-p": "1"})
    marker = f"Split from {o} (candidate ranking {TID})"
    planted = mk(env, "part one", (CAND, "role:implementer"), **{"-d": marker})
    hk = [{"type": "split", "ids": [o], "parts": ["part one", "part two"]}]
    s = state(env, hk=hk)
    monkeypatch.setenv("FAKE_BD_FAIL", f"close {o}")
    assert apply(s, ["hk:0"], stale=False, path="accept")[0][1].startswith("failed")
    monkeypatch.delenv("FAKE_BD_FAIL")
    assert apply(s, ["hk:0"], stale=False, path="accept") == [("hk:0", "applied")]
    parts = [
        i
        for i in env.issues(DB).values()
        if i["title"] in ("part one", "part two") and i["id"] != planted
    ]
    assert sorted(p["title"] for p in parts) == ["part one", "part two"]
    assert all(p["labels"] == [CAND] and p["priority"] == 1 for p in parts)
    assert all(p["description"].startswith(marker + ": why") for p in parts)
    assert issue(env, planted)["labels"] == [CAND, "role:implementer"]
    assert issue(env, o)["close_reason"].startswith("Split into ")
    assert [c for c in calls(env) if c[:2] == ["dep", "add"]].count(
        ["dep", "add", parts[0]["id"], o, "--type", "related"]
    ) >= 1


def test_split_copies_notes(env):
    o = mk(env, "orig")
    env.bd(DB, "update", o, "--append-notes", "n1")
    s = state(env, hk=[{"type": "split", "ids": [o], "parts": ["p1", "p2"]}])
    apply(s, ["hk:0"], stale=False, path="accept")
    texts = appended(env)[1:]
    assert texts == [f"Notes of {o} (candidate ranking {TID}):\nn1"] * 2
    reasons = [c[c.index("--reason") + 1] for c in calls(env) if "--reason" in c]
    assert reasons
    for text in texts + reasons:
        assert f"candidate ranking {TID}" in text


@pytest.mark.parametrize(
    "change",
    [
        lambda ws, i: ws.bd(DB, "label", "add", i, "role:implementer"),
        lambda ws, i: ws.bd(DB, "label", "add", i, "needs-human"),
        lambda ws, i: ws.bd(DB, "close", i),
    ],
)
def test_req140_e_changed_candidate_is_skipped_without_write(env, change, capsys):
    a, b = mk(env, "a"), mk(env, "b")
    s = state(env, [{"name": "z", "candidates": [a, b]}])
    change(env, b)
    env.log.write_text("")
    assert apply(s, ["batch:z"], stale=False, path="accept") == [("batch:z", "skipped")]
    assert writes(env) == [] and s["candidates"]["applied"] == []
    assert (
        f"candidates: batch:z skipped: {b} is no longer an open candidate"
        in capsys.readouterr().out
    )


def test_req140_e_epic_is_skipped(env):
    e = mk(env, "e", **{"-t": "epic"})
    s = state(env, [{"name": "z", "candidates": [e]}])
    env.log.write_text("")
    assert apply(s, ["batch:z"], stale=False, path="accept") == [("batch:z", "skipped")]
    assert writes(env) == []


def test_req140_e_merge_target_is_rechecked(env):
    t, d = mk(env, "t"), mk(env, "d")
    s = state(env, hk=[{"type": "merge", "ids": [d], "target": t}])
    env.bd(DB, "label", "add", t, "role:implementer")
    env.log.write_text("")
    assert apply(s, ["hk:0"], stale=False, path="accept") == [("hk:0", "skipped")]
    assert writes(env) == []


def test_req140_e_unknown_db_and_req141_d_option_like_id_are_skipped(env):
    a = mk(env, "a")
    s = state(env, [{"name": "z", "candidates": [a]}], where={a: "nowhere"})
    assert dict(ranking(s).ranking().where) == {}
    assert apply(s, ["batch:z"], stale=False, path="accept") == [("batch:z", "skipped")]
    s = state(
        env,
        [{"name": "y", "candidates": ["-x"]}],
        hk=[{"type": "close", "ids": ["-x"], "target": a}],
        where={"-x": DB},
    )
    got = apply(s, ["batch:y", "hk:0"], stale=False, path="accept")
    assert [o for _, o in got] == ["skipped", "skipped"]
    assert not any("-x" in c for c in calls(env))


def test_req142_e_failed_key_does_not_stop_next_and_is_logged(env, monkeypatch, capsys):
    a, b = mk(env, "a"), mk(env, "b")
    s = state(
        env,
        [{"name": "one", "candidates": [a]}, {"name": "two", "candidates": [b]}],
    )
    monkeypatch.setenv("FAKE_BD_FAIL", f"label add {a}")
    got = apply(s, ["batch:one", "batch:two"], stale=False, path="level 2")
    assert got[0][1].startswith("failed (") and got[1] == ("batch:two", "applied")
    assert s["candidates"]["applied"] == ["batch:two"]
    out = capsys.readouterr().out
    assert "candidates: batch:one failed: " in out
    assert f"candidates: batch:two applied (level 2, ranking {TID})" in out
    assert apply(s, ["batch:two"], stale=False, path="accept") == [("batch:two", "already applied")]


def test_link_refused_by_bd_is_a_failure(env, monkeypatch, capsys):
    a, b = mk(env, "a"), mk(env, "b")
    s = state(env, hk=[{"type": "link", "ids": [a, b]}])
    monkeypatch.setenv("FAKE_BD_FAIL", "dep add")
    assert apply(s, ["hk:0"], stale=False, path="accept")[0][1].startswith("failed")
    assert f"candidates: hk:0 link {a} {b} failed" in capsys.readouterr().out


def test_unknown_key_and_missing_ticket_are_skipped(env):
    a = mk(env, "a")
    s = state(env, [{"name": "z", "candidates": [a]}])
    assert apply(s, ["batch:nope", "hk:7"], stale=False, path="accept") == [
        ("batch:nope", "skipped"),
        ("hk:7", "skipped"),
    ]
    s["candidates"]["ticket"] = None
    assert apply(s, ["batch:z"], stale=False, path="accept") == [("batch:z", "skipped")]


def test_req141_f_no_call_adds_a_role_label(env):
    a, b, c = mk(env, "a"), mk(env, "b"), mk(env, "c", **{"-d": "d"})
    s = state(
        env,
        [{"name": "z", "candidates": [a]}],
        [
            {"type": "split", "ids": [c], "parts": ["p1", "p2"]},
            {"type": "merge", "ids": [b], "target": a},
        ],
    )
    apply(s, ["batch:z", "hk:0", "hk:1"], stale=True, path="accept")
    for c_ in calls(env):
        if c_[:2] == ["label", "add"]:
            assert not c_[3].startswith("role:")
        if c_[0] == "create":
            lab = c_[c_.index("-l") + 1] if "-l" in c_ else ""
            assert lab == CAND


# ---- REQ-140 (a), (b), (e) through `orch candidates accept` ----

SYS = "sys"
FIXED_REASONS = ("Covered by ", "Duplicate of ", "Split into ")
FIXED_NOTES = ("Merged from ", "Notes of ")


@pytest.fixture
def cli(workspace, monkeypatch, tmp_path):
    def make(autonomy):
        ws = workspace(extra_roles=RANK_ROLE)
        toml = ws.sys / "orch.toml"
        toml.write_text(toml.read_text() + f"\n[candidates]\nautonomy = {autonomy}\n")
        ws.log = tmp_path / "cli-bd.log"
        monkeypatch.setenv("FAKE_BD_LOG", str(ws.log))
        return ws

    return make


def sys_mk(ws, title, labels=(CAND,), **kw):
    args = ["create", title, "-t", "task", "-l", ",".join(labels)]
    for flag, val in kw.items():
        args += [flag, val]
    return ws.bd(SYS, *args)["id"]


def full_ranking(ws):
    """Two batches and a link, close, merge and split proposal; returns the candidate ids."""
    a, b, c, d, e = (sys_mk(ws, t, **{"-d": f"body of {t}"}) for t in "abcde")
    ws.bd(SYS, "update", d, "--append-notes", "note of d")
    ws.bd(SYS, "update", e, "--append-notes", "note of e")
    s = state(
        ws,
        [{"name": "one", "candidates": [a]}, {"name": "two", "candidates": [b]}],
        [
            {"type": "link", "ids": [a, b]},
            {"type": "close", "ids": [c], "target": a, "reason": "covered"},
            {"type": "merge", "ids": [d], "target": b, "reason": "dup"},
            {"type": "split", "ids": [e], "parts": ["part one", "part two"], "reason": "big"},
        ],
    )
    s["candidates"]["db"] = SYS
    s["candidates"]["where"] = {i: SYS for i in (a, b, c, d, e)}
    _put(ws, s["candidates"])
    code, _, _ = _run(ws, "candidates")
    assert code == 0
    ws.log.write_text("")
    return a, b, c, d, e


def make_epic(ws, i):
    f = ws.root / SYS / ".beads" / "db.json"
    db = json.loads(f.read_text(encoding="utf-8"))
    db["i"][i]["issue_type"] = "epic"
    f.write_text(json.dumps(db), encoding="utf-8")


def flag_values(ws, *flags):
    return [c[i + 1] for c in calls(ws) for i, x in enumerate(c) if x in flags and i + 1 < len(c)]


def no_role_writes(ws):
    for c in calls(ws):
        if c[0] == "create" and "-l" in c:
            assert "role:" not in c[c.index("-l") + 1], c
        if c[:2] == ["label", "add"]:
            assert not c[3].startswith("role:"), c
        assert "--add-label" not in c and "--parent" not in c, c


def test_req140_a_level_0_accept_all_exits_1_and_names_no_candidate(cli):
    ws = cli(0)
    ids = full_ranking(ws)
    code, out, err = _run(ws, "candidates", "accept", "all")
    assert code == 1 and "autonomy 0 writes nothing" in err
    assert not any(i in c for c in calls(ws) for i in ids)
    assert writes(ws) == []
    assert _cand(ws).get("applied", []) == []
    assert all(ws.issues(SYS)[i]["status"] == "open" for i in ids)
    assert all(ws.issues(SYS)[i]["labels"] == [CAND] for i in ids)


def test_req140_b_level_1_accept_1_writes_only_the_first_batch_labels(cli):
    ws = cli(1)
    a, b, *_ = full_ranking(ws)
    code, out, _ = _run(ws, "candidates", "accept", "1")
    assert code == 0 and "1: applied" in out
    assert writes(ws) == [["label", "add", a, "batch:one"]]
    assert not any(b in c for c in calls(ws))
    assert _cand(ws)["applied"] == ["batch:one"]


def test_req140_b_level_1_before_accept_nothing_is_written(cli):
    ws = cli(1)
    ids = full_ranking(ws)
    assert not any(i in c for c in calls(ws) for i in ids)
    assert all(ws.issues(SYS)[i]["labels"] == [CAND] for i in ids)


@pytest.mark.parametrize(
    "change",
    [
        lambda ws, i: ws.bd(SYS, "label", "add", i, "role:implementer"),
        lambda ws, i: ws.bd(SYS, "label", "add", i, "needs-human"),
        lambda ws, i: ws.bd(SYS, "close", i),
        lambda ws, i: make_epic(ws, i),
    ],
    ids=["role", "needs-human", "closed", "epic"],
)
def test_req140_e_accept_skips_a_changed_candidate_and_exits_1(cli, change):
    ws = cli(1)
    a, *_ = full_ranking(ws)
    change(ws, a)
    ws.log.write_text("")
    code, out, _ = _run(ws, "candidates", "accept", "1")
    assert code == 1 and "1: skipped" in out
    assert f"candidates: batch:one skipped: {a} is no longer an open candidate" in out
    assert writes(ws) == []
    assert _cand(ws).get("applied", []) == []


def test_req140_e_where_naming_an_unconfigured_db_is_skipped_by_accept(cli):
    ws = cli(1)
    a, *_ = full_ranking(ws)
    raw = _cand(ws)
    raw["where"][a] = "nowhere"
    _put(ws, raw)
    _run(ws, "candidates")
    ws.log.write_text("")
    code, out, _ = _run(ws, "candidates", "accept", "1")
    assert code == 1 and "1: skipped" in out
    assert writes(ws) == []


# ---- REQ-141 ----


def test_req141_a_stale_removal_only_removes_batch_labels(env):
    a = mk(env, "a")
    old = mk(env, "old", (CAND, "batch:old", "security-sensitive", "docs"))
    s = state(env, [{"name": "a", "candidates": [a]}])
    env.log.write_text("")
    apply(s, ["batch:a"], stale=True, path="level 2")
    removed = [c for c in calls(env) if c[:2] == ["label", "remove"]]
    assert removed == [["label", "remove", old, "batch:old"]]
    assert sorted(issue(env, old)["labels"]) == ["docs", CAND, "security-sensitive"]


def test_req141_a_batch_swap_removes_only_batch_labels(env):
    a = mk(env, "a", (CAND, "batch:x", "needs-human-not", "keep"))
    s = state(env, [{"name": "a", "candidates": [a]}])
    apply(s, ["batch:a"], stale=False, path="accept")
    removed = [c for c in calls(env) if c[:2] == ["label", "remove"]]
    assert removed and all(c[3].startswith("batch:") for c in removed)
    assert "keep" in issue(env, a)["labels"]


def test_req141_b_split_creates_exactly_candidate_label_and_no_parent(env):
    o = mk(env, "orig", **{"-d": "desc"})
    s = state(env, hk=[{"type": "split", "ids": [o], "parts": ["p1", "p2"]}])
    env.log.write_text("")
    assert apply(s, ["hk:0"], stale=False, path="accept") == [("hk:0", "applied")]
    creates = [c for c in calls(env) if c[0] == "create"]
    assert len(creates) == 2
    for c in creates:
        assert c[c.index("-l") + 1] == CAND
        assert "--parent" not in c and "--labels" not in c
    no_role_writes(env)


def test_req141_b_planted_role_part_is_not_reused(env):
    o = mk(env, "orig")
    marker = f"Split from {o} (candidate ranking {TID})"
    planted = mk(env, "p1", (CAND, "role:implementer"), **{"-d": marker})
    s = state(env, hk=[{"type": "split", "ids": [o], "parts": ["p1", "p2"]}])
    apply(s, ["hk:0"], stale=False, path="accept")
    same = [i for i in env.issues(DB).values() if i["title"] == "p1"]
    assert len(same) == 2
    assert issue(env, planted)["labels"] == [CAND, "role:implementer"]
    assert (
        "Split into " in issue(env, o)["close_reason"]
        and planted not in (issue(env, o)["close_reason"])
    )


@pytest.mark.parametrize("part", ["-l role:x", "--labels=role:x", "-p0", "a\nb", "x" * 73])
def test_req141_c_a_bad_stored_part_creates_nothing(env, part):
    o = mk(env, "orig")
    s = state(env, hk=[{"type": "split", "ids": [o], "parts": [part, "ok"]}])
    env.log.write_text("")
    [(_, out)] = apply(s, ["hk:0"], stale=False, path="accept")
    assert out != "applied" and s["candidates"]["applied"] == []
    for c in calls(env):
        if c[0] == "create":
            assert not c[1].startswith("-") and "role:" not in " ".join(c)
    assert issue(env, o)["status"] == "open"


@pytest.mark.parametrize("bad", ["-x", "--all", "-h", "a b", "x;y", "a\nb", "", "x" * 201])
def test_req141_d_an_unusable_stored_id_reaches_no_bd_call(env, bad):
    a = mk(env, "a")
    s = state(
        env,
        [{"name": "y", "candidates": [bad]}],
        hk=[
            {"type": "close", "ids": [bad], "target": a},
            {"type": "link", "ids": [a, bad]},
            {"type": "merge", "ids": [bad], "target": a},
            {"type": "merge", "ids": [a], "target": bad},
        ],
        where={bad: DB, a: DB},
    )
    env.log.write_text("")
    keys = ["batch:y", *[f"hk:{i}" for i in range(4)]]
    apply(s, keys, stale=False, path="accept")
    for c in calls(env):
        assert bad not in c or bad == "", c
    assert writes(env) == []


def test_req141_d_a_split_whose_stored_id_was_dropped_is_not_applied_and_does_not_crash(env):
    a = mk(env, "a")
    s = state(
        env,
        [{"name": "y", "candidates": [a]}],
        hk=[{"type": "split", "ids": ["-x"], "parts": ["p1", "p2"]}],
        where={"-x": DB, a: DB},
    )
    env.log.write_text("")
    got = apply(s, ["hk:0", "batch:y"], stale=False, path="accept")
    assert got[0][1] != "applied" and got[1] == ("batch:y", "applied")
    assert not any("-x" in c for c in calls(env))
    assert [c for c in calls(env) if c[0] == "create"] == []


def test_req141_e_full_accept_all_free_text_starts_with_fixed_text(cli):
    ws = cli(1)
    ids = full_ranking(ws)
    code, out, _ = _run(ws, "candidates", "accept", "all")
    assert code == 0 and out.count(": applied") == 6, out
    reasons = flag_values(ws, "--reason", "-r")
    notes = flag_values(ws, "--append-notes")
    descs = [
        c[c.index("-d") + 1] if "-d" in c else c[c.index("--description") + 1]
        for c in calls(ws)
        if c[0] == "create" and ("-d" in c or "--description" in c)
    ]
    assert len(reasons) == 3 and len(notes) == 3 and len(descs) == 2
    assert all(r.startswith(FIXED_REASONS) for r in reasons), reasons
    assert all(n.startswith(FIXED_NOTES) for n in notes), notes
    assert all(d.startswith("Split from ") for d in descs), descs
    assert ids  # every id was a real candidate
    no_role_writes(ws)


def test_req141_f_full_accept_all_log_has_no_role_write(cli):
    ws = cli(2)
    full_ranking(ws)
    code, _, _ = _run(ws, "candidates", "accept", "all")
    assert code == 0
    assert any(c[0] == "create" for c in calls(ws))
    no_role_writes(ws)
    for i in ws.issues(SYS).values():
        if "Split from" in (i.get("description") or ""):
            assert i["labels"] == [CAND]


# ---- REQ-142 ----


def test_req142_a_accept_twice_makes_no_second_write(cli):
    ws = cli(1)
    full_ranking(ws)
    assert _run(ws, "candidates", "accept", "1")[1].count("1: applied") == 1
    ws.log.write_text("")
    code, out, _ = _run(ws, "candidates", "accept", "1")
    assert code == 0 and "1: already applied" in out and "applied (" not in out
    assert writes(ws) == []
    code, out, _ = _run(ws, "candidates", "accept", "all")
    assert code == 0 and "1: already applied" in out and "2: applied" in out


def test_req142_a_key_is_recorded_only_after_all_writes_of_the_key(env, monkeypatch):
    a, b = mk(env, "a"), mk(env, "b")
    s = state(env, [{"name": "z", "candidates": [a, b]}])
    monkeypatch.setenv("FAKE_BD_FAIL", f"label add {b}")
    [(_, out)] = apply(s, ["batch:z"], stale=False, path="accept")
    assert out.startswith("failed") and s["candidates"]["applied"] == []
    monkeypatch.delenv("FAKE_BD_FAIL")
    assert apply(s, ["batch:z"], stale=False, path="accept") == [("batch:z", "applied")]
    assert s["candidates"]["applied"] == ["batch:z"]
    assert sorted(issue(env, b)["labels"]) == ["batch:z", CAND]
    adds = [c for c in calls(env) if c[:2] == ["label", "add"] and c[2] == a]
    assert len(adds) == 1


def test_req142_b_an_already_labelled_candidate_gets_no_label_add(env):
    a = mk(env, "a", (CAND, "batch:z"))
    s = state(env, [{"name": "z", "candidates": [a]}])
    env.log.write_text("")
    assert apply(s, ["batch:z"], stale=False, path="accept") == [("batch:z", "applied")]
    assert [c for c in calls(env) if c[0] == "label"] == []


def test_req142_c_notes_are_appended_before_the_close(env, monkeypatch):
    t, d = mk(env, "target"), mk(env, "dup")
    s = state(env, hk=[{"type": "merge", "ids": [d], "target": t}])
    env.log.write_text("")
    apply(s, ["hk:0"], stale=False, path="accept")
    cs = calls(env)
    i_app = next(i for i, c in enumerate(cs) if "--append-notes" in c)
    i_close = next(i for i, c in enumerate(cs) if c[0] == "close")
    assert i_app < i_close


def test_req142_c_a_second_run_after_a_failed_close_appends_nothing(env, monkeypatch):
    t, d = mk(env, "target"), mk(env, "dup")
    s = state(env, hk=[{"type": "merge", "ids": [d], "target": t}])
    monkeypatch.setenv("FAKE_BD_FAIL", f"close {d}")
    apply(s, ["hk:0"], stale=False, path="accept")
    monkeypatch.delenv("FAKE_BD_FAIL")
    env.log.write_text("")
    assert apply(s, ["hk:0"], stale=False, path="accept") == [("hk:0", "applied")]
    assert [c for c in calls(env) if "--append-notes" in c] == []


def test_req142_d_a_failed_split_close_then_a_rerun_reuses_the_parts(env, monkeypatch):
    o = mk(env, "orig", **{"-d": "desc"})
    s = state(env, hk=[{"type": "split", "ids": [o], "parts": ["q1", "q2"]}])
    monkeypatch.setenv("FAKE_BD_FAIL", f"close {o}")
    apply(s, ["hk:0"], stale=False, path="accept")
    monkeypatch.delenv("FAKE_BD_FAIL")
    env.log.write_text("")
    assert apply(s, ["hk:0"], stale=False, path="accept") == [("hk:0", "applied")]
    assert [c for c in calls(env) if c[0] == "create"] == []
    titles = [i["title"] for i in env.issues(DB).values()]
    assert titles.count("q1") == 1 and titles.count("q2") == 1


def test_req142_e_failing_label_add_exits_1_and_the_next_key_is_applied(cli, monkeypatch):
    ws = cli(1)
    a, b, *_ = full_ranking(ws)
    monkeypatch.setenv("FAKE_BD_FAIL", f"label add {a}")
    code, out, _ = _run(ws, "candidates", "accept", "1", "2")
    assert code == 1
    assert "1: failed (" in out and "2: applied" in out
    assert "candidates: batch:one failed: " in out
    assert _cand(ws)["applied"] == ["batch:two"]
    assert "batch:two" in ws.issues(SYS)[b]["labels"]


# ---- REQ-148 ----


def test_req148_a_accept_logs_one_applied_line_per_key_with_path_and_ticket(cli):
    ws = cli(1)
    full_ranking(ws)
    code, out, _ = _run(ws, "candidates", "accept", "1", "2", "3")
    assert code == 0
    for k in ("batch:one", "batch:two", "hk:0"):
        assert out.count(f"candidates: {k} applied (accept, ranking {TID})") == 1, out
    assert out.count(" applied (") == 3


def test_req148_b_a_skipped_and_a_failed_key_are_logged_with_their_key(env, monkeypatch, capsys):
    a, b, c = mk(env, "a"), mk(env, "b"), mk(env, "c")
    env.bd(DB, "close", c)
    s = state(
        env,
        [{"name": "one", "candidates": [a]}, {"name": "gone", "candidates": [c]}],
        [{"type": "link", "ids": [a, b]}],
    )
    monkeypatch.setenv("FAKE_BD_FAIL", "dep add")
    got = apply(s, ["batch:gone", "hk:0", "batch:one"], stale=False, path="accept")
    assert [o.split(" ")[0] for _, o in got] == ["skipped", "failed", "applied"]
    out = capsys.readouterr().out
    assert f"candidates: batch:gone skipped: {c} is no longer an open candidate" in out
    assert "candidates: hk:0 failed: " in out
    assert f"candidates: batch:one applied (accept, ranking {TID})" in out


def test_req148_c_every_close_reason_and_note_names_the_ranking(cli):
    ws = cli(1)
    full_ranking(ws)
    code, _, _ = _run(ws, "candidates", "accept", "all")
    assert code == 0
    texts = flag_values(ws, "--reason", "--append-notes")
    assert len(texts) >= 5
    for t in texts:
        assert f"candidate ranking {TID}" in t, t


def test_req148_d_applied_ticket_and_at_stay_after_accept(cli):
    ws = cli(1)
    full_ranking(ws)
    before = _cand(ws)
    assert _run(ws, "candidates", "accept", "all")[0] == 0
    after = _cand(ws)
    assert after["applied"] == ["batch:one", "batch:two", "hk:0", "hk:1", "hk:2", "hk:3"]
    assert after["ticket"] == before["ticket"] == TID and after["at"] == before["at"]
    assert _run(ws, "candidates", "accept", "all")[0] == 0
    assert _cand(ws)["applied"] == after["applied"]


FORGED = ("--all", "-x", "role:x", "rm -rf", "x-1", "nope")


def _forged_state(ws, good):
    s = state(ws, [{"name": "good", "candidates": [good, "--all", "-x"]}], where={good: DB})
    c = s["candidates"]
    c["batches"].insert(0, {"name": "role:x", "candidates": [good], "size": "S"})
    c["housekeeping"] = [{"type": "close", "ids": ["-x", "--all"], "target": good}]
    c["where"].update({"x-1": "nope", "--all": DB, "-x": DB})
    c["shown"] = {
        "ticket": TID,
        "at": c["at"],
        "keys": ["rm -rf", "batch:-x", "hk:01", "batch:good"],
    }
    return s


def _no_forged(ws):
    # the stale pass lists candidates with a literal `list --all`; only that call may hold it
    for c in calls(ws):
        if c[:2] == ["list", "--all"]:
            c = c[2:]
        for bad in FORGED:
            assert not any(bad in a for a in c), (bad, c)


def _assert_clean(ws, good):
    _no_forged(ws)
    w = writes(ws)
    assert w and all(c[:2] == ["label", "add"] and c[3] == "batch:good" for c in w), w
    assert "batch:good" in issue(ws, good)["labels"]


def test_req146_c_forged_entry_apply_makes_only_valid_write(env):
    good = mk(env, "good")
    s = _forged_state(env, good)
    got = apply(s, ["batch:role:x", "hk:0", "hk:01", "batch:good"], stale=True, path="accept")
    assert got[0] == ("batch:role:x", "skipped") and got[2] == ("hk:01", "skipped")
    assert got[3] == ("batch:good", "applied")
    assert [c for c in writes(env) if "close" in c] == []
    _no_forged(env)
    assert issue(env, good)["status"] != "closed"


def test_req146_c_forged_entry_cli_accept_all_makes_only_valid_write(
    workspace, monkeypatch, tmp_path
):
    import subprocess
    import sys

    env = workspace(
        extra_roles='\n[roles.rank]\nlevel = "system"\nkind = "rank"\ntool = "fake"\n'
        'prompt = "ranker.md"\n'
    )
    C.__init__()
    C.load(env.sys / "orch.toml")
    env.log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(env.log))
    good = mk(env, "good")
    toml = env.sys / "orch.toml"
    toml.write_text(toml.read_text() + "\n[candidates]\nautonomy = 1\n")
    f = env.sys / ".orchestra" / "state.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(_forged_state(env, good)), encoding="utf-8")
    env.log.unlink(missing_ok=True)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "candidates", "accept", "all"],
        cwd=env.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == "1: applied"
    _assert_clean(env, good)


# ---- REQ-503: applying a triage verdict ----


def triage_state(ws, bid, reason="needs a design", origin="agent"):
    s = state(ws)
    c = s["candidates"]
    c["triage"] = [{"id": bid, "verdict": "design-sized", "reason": reason}]
    c["bug_where"] = {bid: DB}
    c["bug_origin"] = {bid: origin}
    s["tickets"] = {}
    return s


def agent_bug(ws, title="x-8"):
    return mk(
        ws,
        title,
        ("backlog", "role:worker"),
        **{"-p": "4", "-d": "Found while working on sys-1: broken"},
    )


def test_req503_agent_filed_bug_converted(env):
    bid = agent_bug(env)
    s = triage_state(env, bid)
    assert apply(s, ["tr:0"], stale=False, path="accept") == [("tr:0", "applied")]
    got = issue(env, bid)
    assert got["labels"] == [CAND]
    assert got["priority"] == 1
    assert got["notes"] == f"Triaged as design-sized by candidate ranking {TID}: needs a design"


def test_req503_human_filed_bug_accepted(env):
    bid = mk(env, "x-9", ("role:worker",), **{"-p": "2"})
    s = triage_state(env, bid, origin="human")
    assert apply(s, ["tr:0"], stale=False, path="accept") == [("tr:0", "applied")]
    got = issue(env, bid)
    assert got["labels"] == [CAND] and got["priority"] == 2
    assert not any("--priority" in c for c in calls(env))


def test_req503_started_meanwhile(env, capsys):
    bid = agent_bug(env)
    s = triage_state(env, bid)
    s["tickets"] = {f"{DB}:{bid}": {"branch": "feature/x-8"}}
    env.log.write_text("")
    assert apply(s, ["tr:0"], stale=False, path="accept") == [("tr:0", "skipped")]
    assert writes(env) == []
    assert bid in capsys.readouterr().out
    assert sorted(issue(env, bid)["labels"]) == ["backlog", "role:worker"]


def test_req503_applied_twice(env):
    bid = agent_bug(env)
    s = triage_state(env, bid)
    apply(s, ["tr:0"], stale=False, path="accept")
    env.log.write_text("")
    candidates._apply_triage(s, 0, s["candidates"]["triage"][0], ranking(s).ranking(), TID)
    assert writes(env) == []
    assert issue(env, bid)["notes"].count("Triaged as design-sized") == 1


def test_req503_no_role_label_added(env):
    bid = agent_bug(env)
    apply(triage_state(env, bid), ["tr:0"], stale=False, path="accept")
    adds = [c for c in calls(env) if c[:2] == ["label", "add"]]
    assert adds == [["label", "add", bid, CAND]]


# ---- REQ-505: applying a bug batch ----


@pytest.fixture
def python_bd(monkeypatch):
    """The Python fake `bd`: only it reparents with `update --parent` (the Go fake cannot)."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")


def bug_batch_state(ws, ids, name="gate-bugs"):
    s = state(ws)
    c = s["candidates"]
    c["bug_batches"] = [{"name": name, "bugs": list(ids), "reason": "r"}]
    c["bug_where"] = {i: DB for i in ids}
    c["bug_origin"] = {i: "agent" for i in ids}
    s["tickets"] = {}
    return s


def two_bugs(ws):
    a = mk(ws, "x-7", ("role:worker",), **{"-p": "3"})
    b = mk(ws, "x-9", ("role:worker",), **{"-p": "2"})
    return a, b


def epics(ws):
    return [i for i in ws.issues(DB).values() if i["issue_type"] == "epic"]


def test_req505_batch_applied(python_bd, env, monkeypatch):
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    a, b = two_bugs(env)
    s = bug_batch_state(env, [a, b])
    assert apply(s, ["bugs:gate-bugs"], stale=False, path="accept") == [
        ("bugs:gate-bugs", "applied")
    ]
    (epic,) = epics(env)
    assert epic["title"] == "Bug batch gate-bugs" and epic["labels"] == []
    assert epic["priority"] == 2
    assert issue(env, a)["parent"] == epic["id"] == issue(env, b)["parent"]
    assert issue(env, a)["labels"] == ["role:worker"]
    assert s["specs"][f"{DB}:bug-batch/gate-bugs"] == {
        "format": "bugs",
        "tickets": {a: [], b: []},
        "tasks": {},
        "epic": epic["id"],
        "integration": True,
        "version": 1,
        "schema": 1,
        "node": "tickets",
    }


def test_req505_no_integration_branches(python_bd, env, capsys):
    a, b = two_bugs(env)
    s = bug_batch_state(env, [a, b])
    env.log.write_text("")
    assert apply(s, ["bugs:gate-bugs"], stale=False, path="accept") == [
        ("bugs:gate-bugs", "skipped")
    ]
    assert writes(env) == []
    assert (
        f"candidates: bugs:gate-bugs skipped: {DB} has no integration branches"
        in capsys.readouterr().out
    )
    assert "bugs:gate-bugs" not in s["candidates"]["applied"]
    assert "specs" not in s


def test_req505_one_member_left(python_bd, env, monkeypatch, capsys):
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    a, b = two_bugs(env)
    s = bug_batch_state(env, [a, b])
    s["tickets"] = {f"{DB}:{b}": {"branch": "feature/x-9"}}
    env.log.write_text("")
    assert apply(s, ["bugs:gate-bugs"], stale=False, path="accept") == [
        ("bugs:gate-bugs", "skipped")
    ]
    assert epics(env) == [] and not any("--parent" in c for c in calls(env))
    assert b in capsys.readouterr().out


def test_req505_applied_twice(python_bd, env, monkeypatch):
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    a, b = two_bugs(env)
    s = bug_batch_state(env, [a, b])
    apply(s, ["bugs:gate-bugs"], stale=False, path="accept")
    env.log.write_text("")
    c = s["candidates"]
    candidates._apply_bug_batch(s, "gate-bugs", c["bug_batches"][0], ranking(s).ranking(), TID)
    assert writes(env) == []
    assert len(epics(env)) == 1


def test_req505_second_parent_write_fails_then_retry_finishes(python_bd, env, monkeypatch):
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    a, b = two_bugs(env)
    s = bug_batch_state(env, [a, b])
    monkeypatch.setenv("FAKE_BD_FAIL", f"update {b} --parent")
    [(_, out)] = apply(s, ["bugs:gate-bugs"], stale=False, path="accept")
    assert out.startswith("failed")
    monkeypatch.delenv("FAKE_BD_FAIL")
    assert apply(s, ["bugs:gate-bugs"], stale=False, path="accept") == [
        ("bugs:gate-bugs", "applied")
    ]
    (epic,) = epics(env)
    assert issue(env, a)["parent"] == epic["id"] == issue(env, b)["parent"]
    assert set(s["specs"][f"{DB}:bug-batch/gate-bugs"]["tickets"]) == {a, b}


# ---- REQ-503: stale rankings and refused writes (ADR-0097 Decisions 5, 6) ----


def test_req503_ticket_human_filed_in_live_recheck_keeps_priority(env):
    # ranked as agent-filed, but `backlog` was removed afterwards: converted, priority untouched
    bid = mk(env, "x-8", ("role:worker",), **{"-p": "3", "-d": "Found while working on sys-1: x"})
    s = triage_state(env, bid, origin="agent")
    assert apply(s, ["tr:0"], stale=False, path="level 2") == [("tr:0", "applied")]
    got = issue(env, bid)
    assert got["labels"] == [CAND] and got["priority"] == 3
    assert not any("--priority" in c for c in calls(env))


@pytest.mark.parametrize("change", ["parent", "hold", "plan"])
def test_req503_ticket_changed_after_ranking_is_skipped(env, capsys, monkeypatch, change):
    bid = agent_bug(env)
    s = triage_state(env, bid)
    if change == "parent":  # the fake bd shows no parent field: the live row gets one
        real = candidates.issue
        monkeypatch.setattr(candidates, "issue", lambda db, i: {**real(db, i), "parent": "sys-1"})
    elif change == "hold":
        env.bd(DB, "label", "add", bid, "needs-human")
    else:
        s["specs"] = {f"{DB}:spec": {"tickets": {bid: {}}}}
    env.log.write_text("")
    assert apply(s, ["tr:0"], stale=False, path="level 2") == [("tr:0", "skipped")]
    assert writes(env) == []
    assert bid in capsys.readouterr().out
    assert CAND not in issue(env, bid)["labels"]
    assert s["candidates"]["applied"] == []


def test_req503_refused_label_write_after_note_then_second_apply_finishes(env, monkeypatch):
    bid = agent_bug(env)
    s = triage_state(env, bid)
    monkeypatch.setenv("FAKE_BD_FAIL", f"label add {bid}")
    [(k, out)] = apply(s, ["tr:0"], stale=False, path="accept")
    assert k == "tr:0" and out.startswith("failed") and s["candidates"]["applied"] == []
    assert len(appended(env)) == 1
    monkeypatch.delenv("FAKE_BD_FAIL")
    assert apply(s, ["tr:0"], stale=False, path="accept") == [("tr:0", "applied")]
    assert len(appended(env)) == 1
    got = issue(env, bid)
    assert got["notes"].count("Triaged as design-sized") == 1
    assert got["labels"] == [CAND]


def test_req503_injected_tr_key_out_of_range_or_malformed_writes_nothing(env):
    bid = agent_bug(env)
    s = triage_state(env, bid)
    env.log.write_text("")
    keys = ["tr:1", "tr:99", "tr:-1", "tr:01", "tr:x", "tr:0 ", "bugs:nope", "bugs:-x"]
    got = apply(s, keys, stale=False, path="accept")
    assert [o for _, o in got] == ["skipped"] * len(keys)
    assert writes(env) == []
    assert s["candidates"]["applied"] == []


def _ensure(key, rec):
    """`ensure_integration` over the stored entry `rec`; every write reaches `rec` itself."""
    from beads_orch.app import gitops

    s = {"specs": {key: rec}}
    return gitops.ensure_integration(DB, change_repo(s).get(DB, key.partition(":")[2]), s)


def _bug_batch_rec(a, b, epic, **extra):
    return {
        "format": "bugs",
        "tickets": {a: [], b: []},
        "tasks": {},
        "epic": epic,
        "integration": True,
        **extra,
    }


@pytest.mark.parametrize("bad", [{"tickets": ["x"]}, {"tickets": "x"}, {"tickets": None}, {}])
def test_req505_existing_malformed_record_is_replaced_without_an_exception(
    python_bd, env, monkeypatch, bad
):
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    a, b = two_bugs(env)
    s = bug_batch_state(env, [a, b])
    s["specs"] = {f"{DB}:bug-batch/gate-bugs": {"format": "bugs", **bad}}  # no epic either
    assert apply(s, ["bugs:gate-bugs"], stale=False, path="accept") == [
        ("bugs:gate-bugs", "applied")
    ]
    (epic,) = epics(env)
    rec = s["specs"][f"{DB}:bug-batch/gate-bugs"]
    assert rec["epic"] == epic["id"] and set(rec["tickets"]) == {a, b}


def test_req506_held_member_is_dropped_and_the_other_one_alone_does_not_make_a_batch(
    python_bd, env, monkeypatch, capsys
):
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    a, b = two_bugs(env)
    env.bd(DB, "label", "add", b, "needs-human")
    s = bug_batch_state(env, [a, b])
    env.log.write_text("")
    assert apply(s, ["bugs:gate-bugs"], stale=False, path="accept") == [
        ("bugs:gate-bugs", "skipped")
    ]
    assert epics(env) == [] and not any("--parent" in c for c in calls(env))
    assert f"dropped {b}" in capsys.readouterr().out
    assert "specs" not in s


def test_req506_held_member_of_a_recorded_batch_is_not_reparented(python_bd, env, monkeypatch):
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    a, b = two_bugs(env)
    c3 = mk(env, "x-10", ("role:worker",), **{"-p": "2"})
    s = bug_batch_state(env, [a, b, c3])
    apply(s, ["bugs:gate-bugs"], stale=False, path="accept")
    (epic,) = epics(env)
    env.bd(DB, "label", "add", b, "needs-human")
    env.log.write_text("")
    cand = s["candidates"]
    candidates._apply_bug_batch(s, "gate-bugs", cand["bug_batches"][0], ranking(s).ranking(), TID)
    assert writes(env) == []  # the held member keeps its place; nothing is changed or merged
    assert issue(env, b)["parent"] == epic["id"]
    assert set(s["specs"][f"{DB}:bug-batch/gate-bugs"]["tickets"]) == {a, b, c3}


def _repo_of(env):
    from beads_orch.app import gitops

    return gitops.repo_path(DB)


def _git(repo, *args):
    import subprocess

    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()


def test_req506_foreign_fix_branch_blocks_the_record_and_is_not_reset(python_bd, env, monkeypatch):
    from beads_orch.app import gitops

    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    a, b = two_bugs(env)
    s = bug_batch_state(env, [a, b])
    apply(s, ["bugs:gate-bugs"], stale=False, path="accept")
    key = f"{DB}:bug-batch/gate-bugs"
    rec = s["specs"][key]
    repo = _repo_of(env)
    base = gitops.base_of(DB)
    _git(repo, "branch", "fix/bugs-gate-bugs", base)
    # a commit of its own makes it foreign (a branch at a base commit is adopted, mf3l)
    own = _git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit-tree",
        "-p",
        "fix/bugs-gate-bugs",
        "-m",
        "own",
        "fix/bugs-gate-bugs^{tree}",
    )
    _git(repo, "update-ref", "refs/heads/fix/bugs-gate-bugs", own)
    before = _git(repo, "rev-parse", "fix/bugs-gate-bugs")
    assert _ensure(key, rec) is False
    assert rec["blocked"].startswith("branch fix/bugs-gate-bugs exists and was not created by orch")
    assert "integration_branch" not in rec
    assert "needs-human" in issue(env, rec["epic"])["labels"]
    assert _git(repo, "rev-parse", "fix/bugs-gate-bugs") == before


@pytest.mark.parametrize("name", ["a..b", "x@{1}", "x.lock", "a b", "x~1"])
def test_req506_bad_batch_name_blocks_the_record_and_creates_no_branch(
    python_bd, env, monkeypatch, name
):

    a, b = two_bugs(env)
    epic = env.bd(DB, "create", "Bug batch x", "-t", "epic")["id"]
    key = f"{DB}:bug-batch/{name}"
    rec = _bug_batch_rec(a, b, epic)
    repo = _repo_of(env)
    heads = _git(repo, "branch", "--list")
    assert _ensure(key, rec) is False
    assert "gives no valid branch name" in rec["blocked"]
    assert "needs-human" in issue(env, epic)["labels"]
    assert _git(repo, "branch", "--list") == heads and "integration_branch" not in rec


def test_req506_bug_batch_merge_never_pushes_or_tags(python_bd, env, monkeypatch):
    from beads_orch.app import gitops

    a, b = two_bugs(env)
    epic = env.bd(DB, "create", "Bug batch x", "-t", "epic")["id"]
    key = f"{DB}:bug-batch/gate-bugs"
    rec = _bug_batch_rec(a, b, epic)
    repo = _repo_of(env)
    base = gitops.base_of(DB)
    seen: list[tuple] = []
    real = gitops.git

    def spy(*args, **kw):
        seen.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    assert _ensure(key, rec) is True
    assert rec["integration_branch"] == "fix/bugs-gate-bugs"
    _git(repo, "checkout", "-q", "fix/bugs-gate-bugs")
    (repo / "bug.txt").write_text("fix\n")
    _git(repo, "add", "bug.txt")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "fix")
    _git(repo, "checkout", "-q", base)
    ok, kind, why = _vcs_merge_into(DB, "fix/bugs-gate-bugs", base, allowed=lambda t: t == base)
    assert ok, (kind, why)
    assert _git(repo, "show", f"{base}:bug.txt") == "fix"
    verbs = {x for args in seen for x in args[:1]}
    assert "push" not in verbs and "tag" not in verbs
    assert not any(x in ("push", "tag", "--tags") for args in seen for x in args)
    assert _git(repo, "tag", "--list") == ""


def test_close_row_with_all_candidates_closed_is_already_done_and_recorded(env):
    a, b = mk(env, "a"), mk(env, "b")
    env.bd(DB, "close", a)
    s = state(env, hk=[{"type": "close", "ids": [a], "target": b}])
    env.log.write_text("")
    assert apply(s, ["hk:0"], stale=False, path="accept") == [("hk:0", "already done")]
    assert writes(env) == [] and s["candidates"]["applied"] == ["hk:0"]


def test_settle_closed_records_only_close_rows_whose_candidates_are_all_closed(env):
    a, b, c = mk(env, "a"), mk(env, "b"), mk(env, "c")
    env.bd(DB, "close", a)
    s = state(
        env,
        hk=[
            {"type": "close", "ids": [a], "target": b},
            {"type": "close", "ids": [a, c], "target": b},
            {"type": "link", "ids": [a, b]},
        ],
    )
    assert candidates.settle_closed(s) == ["hk:0"]
    assert s["candidates"]["applied"] == ["hk:0"]


def _full_slots(s):
    s["pipeline"] = {
        DB: {
            "in_flight": [
                {
                    "name": "y",
                    "key": f"{DB}:changes/y",
                    "change_ticket": None,
                    "plan": "x-1",
                    "run": "a" * 12,
                }
            ]
        }
    }


def test_req573_batch_applied_while_the_slots_are_full(python_bd, env, monkeypatch):
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    monkeypatch.setattr(C, "pipelines", {DB: {"max_changes": 1}}, raising=False)
    a, b = two_bugs(env)
    s = bug_batch_state(env, [a, b])
    _full_slots(s)
    assert apply(s, ["bugs:gate-bugs"], stale=False, path="accept") == [
        ("bugs:gate-bugs", "applied")
    ]
    (epic,) = epics(env)
    assert issue(env, a)["parent"] == epic["id"] == issue(env, b)["parent"]
    rec = s["specs"][f"{DB}:bug-batch/gate-bugs"]
    assert rec["slot"] == "waiting" and isinstance(rec["slot_since"], str)
    # a second apply keeps the fields
    since = rec["slot_since"]
    c = s["candidates"]
    candidates._apply_bug_batch(s, "gate-bugs", c["bug_batches"][0], ranking(s).ranking(), TID)
    assert rec["slot"] == "waiting" and rec["slot_since"] == since


def test_req575_expedited_member_takes_no_waiting_slot(python_bd, env, monkeypatch):
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    monkeypatch.setattr(C, "pipelines", {DB: {"max_changes": 1}}, raising=False)
    a, b = two_bugs(env)
    s = bug_batch_state(env, [a, b])
    _full_slots(s)
    s["expedited"] = [{"db": DB, "kind": "ticket", "id": b, "since": "2026-10-19T09:00:00Z"}]
    apply(s, ["bugs:gate-bugs"], stale=False, path="accept")
    rec = s["specs"][f"{DB}:bug-batch/gate-bugs"]
    assert "slot" not in rec and "slot_since" not in rec
