"""candidates.apply and auto_keys against the fake bd (ADR-0025 Decision 7)."""

from __future__ import annotations

import json

import pytest

from beads_orch import candidates
from beads_orch.candidates import apply, auto_keys, entry
from beads_orch.config import C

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


def test_batch_replaces_old_label_and_adds_only_if_missing(env):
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
    assert auto_keys(entry(s)) == ["hk:0"]


def test_auto_keys_lists_batches_then_links(env):
    a, b = mk(env, "a"), mk(env, "b")
    s = state(
        env,
        [{"name": "n1", "candidates": [a]}, {"name": "n2", "candidates": [b]}],
        [{"type": "close", "ids": [a], "target": b}, {"type": "link", "ids": [a, b]}],
    )
    assert auto_keys(entry(s)) == ["batch:n1", "batch:n2", "hk:1"]


def test_merge_appends_once_when_first_close_fails(env, monkeypatch):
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
    assert text.startswith("Merged from ") and len(text) <= 60_000 + len(candidates.CUT_NOTE)
    assert text.endswith(candidates.CUT_NOTE)


def test_split_twice_creates_parts_once(env, monkeypatch):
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
def test_changed_candidate_is_skipped_without_write(env, change, capsys):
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


def test_epic_is_skipped(env):
    e = mk(env, "e", **{"-t": "epic"})
    s = state(env, [{"name": "z", "candidates": [e]}])
    env.log.write_text("")
    assert apply(s, ["batch:z"], stale=False, path="accept") == [("batch:z", "skipped")]
    assert writes(env) == []


def test_merge_target_is_rechecked(env):
    t, d = mk(env, "t"), mk(env, "d")
    s = state(env, hk=[{"type": "merge", "ids": [d], "target": t}])
    env.bd(DB, "label", "add", t, "role:implementer")
    env.log.write_text("")
    assert apply(s, ["hk:0"], stale=False, path="accept") == [("hk:0", "skipped")]
    assert writes(env) == []


def test_unknown_db_and_option_like_id_are_skipped(env):
    a = mk(env, "a")
    s = state(env, [{"name": "z", "candidates": [a]}], where={a: "nowhere"})
    assert entry(s)["where"] == {}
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


def test_failed_key_does_not_stop_next_and_is_logged(env, monkeypatch, capsys):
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


def test_no_call_adds_a_role_label(env):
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
