# ruff: noqa: F811
"""Reviewed-by trailers: review_trailers, the ticket merge and send_back (ADR-0027 Decision 6)."""

from __future__ import annotations

import ast
import inspect
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.adapters import strategies as adapters_strategies
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.app.agents import Part
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import review as kinds_review
from beads_orch.app.kinds import work
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import config
from beads_orch.platform.config import C
from beads_orch.services import merge as merge_service
from beads_orch.store.tickets import StateTickets, tickets
from tests.fakes.vcs import merge_into as _vcs_merge_into
from tests.integration.test_change_merge import env as change_env  # noqa: F401
from tests.integration.test_gitops import patch_vcs
from tests.integration.test_pipeline_release import env as release_env  # noqa: F401
from tests.integration.test_pipeline_release import run as release_run
from tests.integration.test_req_merge_mechanics import env, g  # noqa: F401
from tests.kinds_modules import patch_kinds

pytestmark = pytest.mark.component("dispatch")


def _entry(s, db, tid):
    """The stored entry of a ticket, created through the repository; it keeps its identity."""
    tickets(s).ticket(db, tid)
    return s["tickets"][f"{db}:{tid}"]


def _rec(**fields):
    """A ticket record with `fields` set, read back through the repository."""
    s: dict = {"index": {}, "tickets": {"db:t": fields}, "reviews": {}, "wps": {}}
    return tickets(s).ticket("db", "t")


def _set_review_tool(s, db, tid, tool):
    repo = tickets(s)
    repo.put(repo.ticket(db, tid).evolve(review_tool=tool))


@pytest.fixture
def tools(monkeypatch):
    tools = {"rev": {"coauthor": "R <r@example.com>"}, "mute": {"coauthor": ""}, "bare": {}}
    _patched = SimpleNamespace(tools=tools, general={})
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)


@pytest.mark.req("REQ-166")
def test_review_trailers_configured_tool(tools):
    assert gitops.review_trailers(_rec(review_tool="rev")) == ("Reviewed-by: R <r@example.com>",)


@pytest.mark.parametrize(
    "st",
    [
        {},
        {"review_tool": 3},
        {"review_tool": "gone"},
        {"review_tool": "mute"},
        {"review_tool": "bare"},
    ],
)
@pytest.mark.req("REQ-166")
def test_review_trailers_ignored(tools, st):
    assert gitops.review_trailers(_rec(**st)) == ()


@pytest.mark.req("REQ-166")
def test_review_trailers_non_string_coauthor(monkeypatch):
    _patched = SimpleNamespace(tools={"rev": {"coauthor": 5}})
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    assert gitops.review_trailers(_rec(review_tool="rev")) == ()


@pytest.mark.req("REQ-166")
def test_send_back_removes_review_tool(monkeypatch):
    monkeypatch.setattr("beads_orch.adapters.git.ops._head", lambda *a, **k: "")
    monkeypatch.setattr("beads_orch.app.gitops._head", lambda *a, **k: "")
    monkeypatch.setattr(gitops, "ticket_base", lambda *a, **k: "develop")
    s = {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    _patched = SimpleNamespace(general={})
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    st = _entry(s, "db", "t-1")
    st["review_tool"] = "rev"
    assert gitops.send_back("db", {"id": "t-1", "labels": []}, s, "why", path="/nowhere")
    assert s["tickets"]["db:t-1"].get("review_tool") is None  # stored as a cleared field


def _is_merge_into(node: ast.Call) -> bool:
    """A call of `merge_into(...)` or of the method `<vcs>.merge_into(...)`."""
    func = node.func
    return getattr(func, "id", "") == "merge_into" or getattr(func, "attr", "") == "merge_into"


@pytest.mark.req("REQ-166")
def test_only_ticket_and_change_merges_pass_trailers():
    # the ticket merge moved to the merge service (REQ-622); the change merge moved to it too
    for module, expected in ((merge_service, {"merge"}),):
        tree = ast.parse(inspect.getsource(module))
        owners = {}
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name != "merge_into":  # not the delegate
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and _is_merge_into(node):
                        owners[(fn.name, node.lineno)] = [k.arg for k in node.keywords]
        passing = {name for (name, _), kws in owners.items() if "trailers" in kws}
        assert passing == expected
        assert {name for name, _ in owners} >= expected


# ---------------------------------------------------------------- review note and review_tool


def _cfg(monkeypatch, tools):
    monkeypatch.setattr(kinds._config, "C", SimpleNamespace(tools=tools, general={}))
    monkeypatch.setattr(adapters_strategies.config, "C", kinds._config.C)
    monkeypatch.setattr(gitops.C, "general", {}, raising=False)


@pytest.mark.req("REQ-165")
def test_review_note_parts(monkeypatch):
    _cfg(
        monkeypatch,
        {
            "codex": {"family": "gpt", "model": "gpt-6"},
            "fam": {"family": "gpt"},
            "none": {},
            "badfam": {"family": "g\u2028x", "model": "m"},
            "badmod": {"family": "f", "model": "m\nTEST: x"},
            "co\x85dex": {"family": "f"},
        },
    )
    assert kinds_review.review_note("codex") == "Reviewed with codex (family gpt, model gpt-6)"
    assert kinds_review.review_note("fam") == "Reviewed with fam (family gpt)"
    assert kinds_review.review_note("none") == "Reviewed with none"
    assert kinds_review.review_note("badfam") == "Reviewed with badfam (model m)"
    assert kinds_review.review_note("badmod") == "Reviewed with badmod (family f)"
    assert kinds_review.review_note("co\x85dex") == ""


def _run_review(
    monkeypatch,
    tool,
    res,
    *,
    notes_error=None,
    unavailable=False,
    meta_kind="ok",
    db="db",
    rid="r-1",
    st_impl=None,
    s=None,
    merge=None,
    real_notes=False,
    row=None,
):
    s = s or {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    if row is None:  # a `row` is a review without a local mapping: only its Beads record knows
        s["reviews"][f"{db}:{rid}"] = "t-1"
    calls, notes = [], []
    if st_impl is None:
        st_impl = {"review_rounds": 0, "review_tool": "old", "findings": ""}

    def fake_notes(db, rid, text):
        notes.append((rid, text))
        if notes_error:
            raise RuntimeError(notes_error)

    roles = {"impl": {"review_role": "review"}} if row is not None else {}
    patch_kinds(monkeypatch, "C", SimpleNamespace(general={}, roles=roles, tools={}), raising=False)
    patch_kinds(monkeypatch, "role_of", lambda issue: "impl", raising=False)
    # prompt fitting reads the real config object (Decision 7)
    for key, value in (("tools", {}), ("general", {}), ("repos", {db: {}})):
        if key not in config.C.__dict__:  # a test that set its own tools keeps them
            monkeypatch.setattr(config.C, key, value, raising=False)
    patch_kinds(monkeypatch, "key", lambda db, rid: f"{db}:{rid}", raising=False)
    labels = ["awaiting-review"] if row is not None else []
    patch_kinds(monkeypatch, "issue", lambda db, i: {"id": i, "labels": labels}, raising=False)
    st_rev = {"attempts": 0, "history": []}
    # the repository keeps the identity of a stored entry, so the caller's dicts see the writes
    s["tickets"].setdefault(f"{db}:t-1", st_impl)
    s["tickets"].setdefault(f"{db}:{rid}", st_rev)
    patch_kinds(monkeypatch, "ticket_base", lambda *a, **k: "develop", raising=False)
    patch_kinds(monkeypatch, "worktree", lambda *a, **k: ("/nowhere", "br"), raising=False)
    patch_kinds(monkeypatch, "_select_tool", lambda *a, **k: tool, raising=False)
    patch_kinds(monkeypatch, "review_avoid_family", lambda *a, **k: None, raising=False)
    patch_kinds(monkeypatch, "ensure_base", lambda *a, **k: ("ok", []), raising=False)
    patch_kinds(monkeypatch, "foreign_commits", lambda *a, **k: None, raising=False)
    patch_kinds(
        monkeypatch, "reference_lease", lambda *a, **k: nullcontext(("/snap", [])), raising=False
    )
    patch_kinds(monkeypatch, "set_status", lambda *a, **k: None, raising=False)
    patch_kinds(monkeypatch, "claimed", lambda *a, **k: True, raising=False)
    patch_kinds(monkeypatch, "render", lambda *a, **k: "p", raising=False)
    patch_kinds(monkeypatch, "ticket_context", lambda *a, **k: "", raising=False)
    # test-seam update required by Decision 7 of prompt-budget: the prompt is built from parts
    patch_kinds(
        monkeypatch, "render_parts", lambda *a, **k: [Part("", "role-prompt", "p")], raising=False
    )
    patch_kinds(
        monkeypatch, "ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")], raising=False
    )
    patch_kinds(monkeypatch, "result_path", lambda p: p, raising=False)
    patch_kinds(
        monkeypatch,
        "run_agent",
        lambda *a, **k: (res is not None, res, {"kind": meta_kind, "tool": tool}),
        raising=False,
    )
    patch_kinds(monkeypatch, "note_run", lambda rec, meta: rec, raising=False)
    patch_kinds(monkeypatch, "handle_unavailable", lambda *a, **k: unavailable, raising=False)
    patch_kinds(monkeypatch, "git", lambda *a, **k: None, raising=False)
    patch_kinds(monkeypatch, "_file_new_threats", lambda *a, **k: None, raising=False)
    patch_kinds(monkeypatch, "label_rm", lambda *a, **k: None, raising=False)
    patch_kinds(
        monkeypatch, "bd_close", lambda db, rid, why: calls.append(("close", why)), raising=False
    )
    if not real_notes:
        patch_kinds(monkeypatch, "notes_append", fake_notes, raising=False)
    patch_kinds(
        monkeypatch,
        "merge_or_hold",
        merge or (lambda *a, **k: calls.append(("merge",))),
        raising=False,
    )
    patch_kinds(monkeypatch, "needs_human", lambda *a, **k: calls.append(("human",)), raising=False)
    patch_kinds(monkeypatch, "escalate", lambda *a, **k: None, raising=False)
    patch_kinds(monkeypatch, "log", lambda m: calls.append(("log", m)), raising=False)
    rc = {}
    kinds_review.process_review(db, row or {"id": rid}, "review", rc, s)
    return st_impl, calls, notes


TOOLS = {"codex": {"family": "gpt", "model": "gpt-6"}, "evil": {}, "co\x85dex": {}}


@pytest.mark.req("REQ-165")
def test_changes_requested_notes_and_pops_review_tool(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    res = {"status": "changes_requested", "findings": ["x"]}
    st, calls, notes = _run_review(monkeypatch, "codex", res)
    assert notes == [("r-1", "Reviewed with codex (family gpt, model gpt-6)")]
    assert st.get("review_tool") is None  # the repository stores a cleared field as None
    assert ("close", "Changes requested") in calls


@pytest.mark.req("REQ-166")
def test_approval_sets_review_tool_from_the_chosen_tool_not_the_result(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    res = {"status": "approved", "tool": "evil", "summary": "Reviewed with gpt-9", "reviewer": "x"}
    st, calls, notes = _run_review(monkeypatch, "codex", res)
    assert notes == [("r-1", "Reviewed with codex (family gpt, model gpt-6)")]
    assert st["review_tool"] == "codex"
    assert [c for c in calls if c[0] != "log"] == [("close", "Approved"), ("merge",)]


@pytest.mark.req("REQ-165")
def test_no_result_and_unavailable_and_tool_failure_write_no_note(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    _, _, notes = _run_review(monkeypatch, "codex", None)
    assert notes == []
    st, _, notes = _run_review(monkeypatch, "codex", {"status": "approved"}, unavailable=True)
    assert notes == [] and st["review_tool"] == "old"
    _, calls, notes = _run_review(monkeypatch, "codex", {"status": "approved"}, meta_kind="tool")
    assert notes == [] and ("human",) in calls


@pytest.mark.req("REQ-165")
def test_failing_note_is_logged_and_the_review_continues(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    st, calls, _ = _run_review(monkeypatch, "codex", {"status": "approved"}, notes_error="boom")
    assert ("log", "r-1: could not note the review tool: boom") in calls
    assert ("close", "Approved") in calls and ("merge",) in calls
    assert st["review_tool"] == "codex"


@pytest.mark.req("REQ-165")
def test_tool_name_with_a_bad_character_writes_no_note(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    st, calls, notes = _run_review(monkeypatch, "co\x85dex", {"status": "approved"})
    assert notes == []
    assert ("close", "Approved") in calls and ("merge",) in calls


@pytest.mark.req("REQ-166")
def test_creating_a_review_pops_review_tool(monkeypatch):
    src = inspect.getsource(work._fx_request_review)  # the effect of the green gate
    assert 'st.pop("review_tool", None)' in src


# ---------------------------------------------------------------- REQ-165 against the fake bd


@pytest.fixture
def bd_ws(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws.log = log
    return ws


def _real_cfg(monkeypatch, tools):
    """Tools on the loaded config, which `bd` calls need (`_cfg` swaps the whole object)."""
    monkeypatch.setattr(C, "tools", tools)


def _bd_calls(ws):
    if not ws.log.exists():
        return []
    return [json.loads(x)["argv"] for x in ws.log.read_text(encoding="utf-8").splitlines()]


def _notes(ws):
    return [a for a in _bd_calls(ws) if "--append-notes" in a]


@pytest.mark.req("REQ-165")
def test_req165_b_note_is_one_bd_update_argument_list(bd_ws, monkeypatch):
    rid = bd_ws.bd("csaf-toolkit", "create", "review", "-l", "")["id"]
    _real_cfg(monkeypatch, TOOLS)
    res = {"status": "changes_requested", "findings": ["x"], "summary": "Reviewed with gpt-9"}
    _run_review(monkeypatch, "codex", res, db="csaf-toolkit", rid=rid, real_notes=True)
    assert _notes(bd_ws) == [
        [
            "update",
            rid,
            "--append-notes",
            "Reviewed with codex (family gpt, model gpt-6)",
        ]
    ]
    assert "gpt-9" not in json.dumps(bd_ws.issues("csaf-toolkit")[rid].get("notes", ""))


@pytest.mark.req("REQ-165")
def test_req165_c_no_result_writes_no_note_call(bd_ws, monkeypatch):
    rid = bd_ws.bd("csaf-toolkit", "create", "review", "-l", "")["id"]
    _real_cfg(monkeypatch, TOOLS)
    _run_review(monkeypatch, "codex", None, db="csaf-toolkit", rid=rid, real_notes=True)
    _run_review(monkeypatch, "codex", {"status": "bogus"}, db="csaf-toolkit", rid=rid)
    assert _notes(bd_ws) == []


@pytest.mark.req("REQ-165")
def test_req165_d_failing_bd_update_is_logged_and_the_review_goes_on(bd_ws, monkeypatch):
    rid = bd_ws.bd("csaf-toolkit", "create", "review", "-l", "")["id"]
    _real_cfg(monkeypatch, TOOLS)
    monkeypatch.setenv("FAKE_BD_FAIL", "--append-notes")
    st, calls, _ = _run_review(
        monkeypatch, "codex", {"status": "approved"}, db="csaf-toolkit", rid=rid, real_notes=True
    )
    logs = [c[1] for c in calls if c[0] == "log"]
    assert any(m.startswith(f"{rid}: could not note the review tool: ") for m in logs)
    assert [c for c in calls if c[0] != "log"] == [("close", "Approved"), ("merge",)]
    assert st["review_tool"] == "codex"
    assert len(_notes(bd_ws)) == 1  # tried once, not retried


@pytest.mark.req("REQ-165")
def test_req165_e_line_break_in_model_or_tool_makes_no_second_line_or_call(bd_ws, monkeypatch):
    rid = bd_ws.bd("csaf-toolkit", "create", "review", "-l", "")["id"]
    tools = {
        "m": {"family": "f", "model": "m\nTEST: x"},
        "g": {"family": "g x", "model": "m"},
        "co\x85dex": {"family": "f"},
        "ok": {},
    }
    _real_cfg(monkeypatch, tools)
    _run_review(
        monkeypatch, "m", {"status": "approved"}, db="csaf-toolkit", rid=rid, real_notes=True
    )
    _run_review(
        monkeypatch, "g", {"status": "approved"}, db="csaf-toolkit", rid=rid, real_notes=True
    )
    texts = [a[-1] for a in _notes(bd_ws)]
    assert texts == ["Reviewed with m (family f)", "Reviewed with g (model m)"]
    assert all(len(x.splitlines()) == 1 and x.startswith("Reviewed") for x in texts)
    _, calls, _ = _run_review(
        monkeypatch,
        "co\x85dex",
        {"status": "approved"},
        db="csaf-toolkit",
        rid=rid,
        real_notes=True,
    )
    assert len(_notes(bd_ws)) == 2  # no call for the tool name with U+0085
    assert [c for c in calls if c[0] != "log"] == [("close", "Approved"), ("merge",)]


@pytest.mark.req("REQ-165")
def test_req165_a_note_without_family_or_model_and_result_text_ignored(monkeypatch):
    _cfg(monkeypatch, {"codex": {}})
    res = {"status": "approved", "summary": "Reviewed with gpt-9", "family": "x", "model": "y"}
    _, _, notes = _run_review(monkeypatch, "codex", res)
    assert notes == [("r-1", "Reviewed with codex")]


@pytest.mark.req("REQ-168")
def test_req168_b_a_note_after_each_of_two_review_runs(bd_ws, monkeypatch):
    r1 = bd_ws.bd("csaf-toolkit", "create", "review one", "-l", "")["id"]
    r2 = bd_ws.bd("csaf-toolkit", "create", "review two", "-l", "")["id"]
    _real_cfg(monkeypatch, TOOLS)
    s = {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    impl = {"review_rounds": 0, "findings": ""}
    changes = {"status": "changes_requested", "findings": ["x"]}
    _run_review(
        monkeypatch, "codex", changes, db="csaf-toolkit", rid=r1, st_impl=impl, s=s, real_notes=True
    )
    _run_review(
        monkeypatch,
        "evil",
        {"status": "approved"},
        db="csaf-toolkit",
        rid=r2,
        st_impl=impl,
        s=s,
        real_notes=True,
    )
    assert [(a[1], a[-1]) for a in _notes(bd_ws)] == [
        (r1, "Reviewed with codex (family gpt, model gpt-6)"),
        (r2, "Reviewed with evil"),
    ]


# ---------------------------------------------------------------- REQ-166 on real git


@pytest.fixture
def rtools(monkeypatch):
    tools = {
        "rev": {"coauthor": "R <r@example.com>"},
        "rev2": {"coauthor": "R2 <r2@example.com>"},
        "evil": {},
        "mute": {"coauthor": ""},
    }
    monkeypatch.setattr(gitops.C, "tools", tools, raising=False)
    return tools


def _subject_and_body(repo, ref="develop"):
    return g(repo, "log", "-1", "--format=%B", ref)


@pytest.mark.req("REQ-166")
def test_req166_a_forged_result_fields_never_reach_the_merge_commit(env, rtools, monkeypatch):  # noqa: F811
    _cfg(monkeypatch, {**rtools})
    st = _entry(env.s, "db", "t-1")
    res = {"status": "approved", "tool": "evil", "coauthor": "Evil <e@x>", "reviewer": "Evil"}
    seen = {}

    def merge(db, impl, s):
        seen["tool"] = st.get("review_tool")  # set before the merge starts
        return gitops.do_merge(db, "t-1", s)

    _run_review(monkeypatch, "rev", res, st_impl=st, s=env.s, merge=merge)
    assert seen["tool"] == "rev" and st["review_tool"] == "rev"
    assert "Evil" not in g(env.repo, "log", "--format=%B%an%ae", "develop")
    assert _subject_and_body(env.repo).endswith("\n\nReviewed-by: R <r@example.com>")


@pytest.mark.req("REQ-166")
def test_req166_b_failed_merge_gate_leaves_no_review_tool_and_the_next_names_the_new_one(
    env,
    rtools,
    monkeypatch,  # noqa: F811
):
    _cfg(monkeypatch, {**rtools})
    st = _entry(env.s, "db", "t-1")
    results = iter([(False, "red", "code"), (True, "", "code")])
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: next(results))
    after = {}

    def merge(db, impl, s):
        ok, why, kind = gitops.do_merge(db, "t-1", s)
        if not ok:
            gitops.reopen_after_merge_failure(db, impl, s, why)
        after["ok"], after["tool"] = ok, env.s["tickets"]["db:t-1"].get("review_tool") or "<none>"

    old = g(env.repo, "rev-parse", "develop")
    _run_review(monkeypatch, "rev", {"status": "approved"}, st_impl=st, s=env.s, merge=merge)
    assert after == {"ok": False, "tool": "<none>"}
    assert env.s["tickets"]["db:t-1"].get("review_tool") is None
    assert g(env.repo, "rev-parse", "develop") == old
    _run_review(
        monkeypatch, "rev2", {"status": "approved"}, rid="r-2", st_impl=st, s=env.s, merge=merge
    )
    assert after["ok"] is True and env.s["tickets"]["db:t-1"]["review_tool"] == "rev2"
    assert _subject_and_body(env.repo).endswith("\n\nReviewed-by: R2 <r2@example.com>")
    assert "R <r@example.com>" not in _subject_and_body(env.repo)


@pytest.mark.req("REQ-166")
@pytest.mark.parametrize("review_tool", [None, 3, "gone", "mute", "evil"])
def test_req166_c_no_trailer_for_a_missing_malformed_or_coauthorless_tool(
    env,
    rtools,
    review_tool,  # noqa: F811
):
    st = _entry(env.s, "db", "t-1")
    if review_tool is not None:
        st["review_tool"] = review_tool
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
    assert "Reviewed-by" not in _subject_and_body(env.repo)
    assert _subject_and_body(env.repo).strip() == "Merge branch 'feature/x' into develop"


@pytest.mark.req("REQ-166")
def test_req166_d_message_ends_with_one_blank_line_and_the_trailer(env, rtools):  # noqa: F811
    _set_review_tool(env.s, "db", "t-1", "rev")
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
    assert g(env.repo, "log", "-1", "--format=%B", "develop") == (
        "Merge branch 'feature/x' into develop\n\nReviewed-by: R <r@example.com>"
    )


@pytest.mark.req("REQ-166")
def test_req166_d_trailers_are_one_per_line_after_one_blank_line(env):  # noqa: F811
    assert _vcs_merge_into(
        "db", "feature/x", "develop", allowed=lambda _b: True, trailers=("A: 1", "B: 2")
    ) == (
        True,
        "",
        "",
    )
    assert g(env.repo, "log", "-1", "--format=%B", "develop") == (
        "Merge branch 'feature/x' into develop\n\nA: 1\nB: 2"
    )


@pytest.mark.req("REQ-166")
@pytest.mark.parametrize("bad", ["a\nb", "x y", "x\x85y", "", 5])
def test_req166_d_malformed_trailer_is_dropped_logged_and_the_merge_done(env, monkeypatch, bad):  # noqa: F811
    logs = []
    monkeypatch.setattr(adapters_git, "log", logs.append)
    assert _vcs_merge_into(
        "db", "feature/x", "develop", allowed=lambda _b: True, trailers=(bad,)
    ) == (True, "", "")
    assert logs == ["feature/x: dropped a malformed merge trailer"]
    assert g(env.repo, "log", "-1", "--format=%B", "develop") == (
        "Merge branch 'feature/x' into develop"
    )


@pytest.mark.req("REQ-166")
def test_req166_d_a_good_trailer_survives_next_to_a_bad_one(env, monkeypatch):  # noqa: F811
    logs = []
    monkeypatch.setattr(adapters_git, "log", logs.append)
    _vcs_merge_into(
        "db", "feature/x", "develop", allowed=lambda _b: True, trailers=("a\nb", "Ok: 1")
    )
    assert g(env.repo, "log", "-1", "--format=%B", "develop").endswith("\n\nOk: 1")
    assert len(logs) == 1


def _merge_into_calls(src):
    out = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Call) and _is_merge_into(node):
            out.append([k.arg for k in node.keywords])
    return out


@pytest.mark.req("REQ-166")
def test_req166_e_change_merge_carries_no_trailer_even_with_an_epic_review_tool(
    change_env, rtools, monkeypatch
):  # noqa: F811
    e = change_env
    monkeypatch.setattr(gitops.C, "tools", rtools, raising=False)
    _set_review_tool(e.s, "db", "epic", "rev")
    seen = []

    def spy(real, branch, target, **kw):
        seen.append(kw.get("trailers"))
        return real.merge_into(branch, target, **kw)

    patch_vcs(monkeypatch, merge_into=spy)
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    assert seen == [()]
    msg = g(e.repo, "log", "-1", "--format=%B", "develop")
    assert "Reviewed-by" not in msg


@pytest.mark.req("REQ-166")
def test_req166_e_release_merges_carry_no_trailer(release_env, monkeypatch):  # noqa: F811
    seen = []
    real_vcs = gitops.vcs

    class Spy:
        def __init__(self, db):
            self._real = real_vcs(db)

        def __getattr__(self, name):
            return getattr(self._real, name)

        def merge_into(self, source, target, **kw):
            seen.append((target, {k for k, v in kw.items() if v and k != "allowed"}))
            return self._real.merge_into(source, target, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.vcs", Spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.vcs", Spy)
    monkeypatch.setattr("beads_orch.app.gitops.vcs", Spy)
    e = release_run(release_env)
    assert e["state"] == "done"
    assert seen == [("main", set()), ("develop", set())]
    for ref in ("main", "develop"):
        assert "Reviewed-by" not in g(release_env.repo, "log", "-1", "--format=%B", ref)
    assert all("trailers" not in kws for kws in _merge_into_calls(inspect.getsource(pipeline)))


@pytest.mark.req("REQ-166")
def test_req166_f_move_branch_called_once_with_the_old_tip(env, monkeypatch):  # noqa: F811
    old = g(env.repo, "rev-parse", "develop")
    moves = []
    real = adapters_git.GitVcs.move_branch

    def spy(self, target, new, old_, *, allowed, message=""):
        moves.append((self.db, target, old_, {"msg": message}))
        return real(self, target, new, old_, allowed=allowed, message=message)

    monkeypatch.setattr(adapters_git.GitVcs, "move_branch", spy)
    assert _vcs_merge_into(
        "db", "feature/x", "develop", allowed=lambda _b: True, trailers=("Reviewed-by: R",)
    ) == (
        True,
        "",
        "",
    )
    assert moves == [("db", "develop", old, {"msg": "orch: merge feature/x"})]
    assert g(env.repo, "rev-parse", "develop") != old


@pytest.mark.req("REQ-166")
def test_req166_f_return_values_unchanged_for_a_moved_target(env, monkeypatch):  # noqa: F811
    old = g(env.repo, "rev-parse", "develop")
    real = adapters_git.GitVcs.move_branch

    def race(self, target, new, old_, *, allowed, message=""):
        g(env.repo, "update-ref", "refs/heads/develop", env.head, old)  # someone else moves it
        return real(self, target, new, old_, allowed=allowed, message=message)

    monkeypatch.setattr(adapters_git.GitVcs, "move_branch", race)
    ok, kind, why = _vcs_merge_into(
        "db", "feature/x", "develop", allowed=lambda _b: True, trailers=("Reviewed-by: R",)
    )
    assert (ok, kind) == (False, "conflict") and why.startswith("target moved: develop changed")
    assert g(env.repo, "rev-parse", "develop") == env.head


@pytest.mark.req("REQ-166")
def test_req166_g_text_from_beads_never_reaches_the_merge_commit(env, rtools, monkeypatch):  # noqa: F811
    forged = "Reviewed-by: CEO <c@x>"
    monkeypatch.setattr(
        "beads_orch.app.gitops.issue",
        lambda db, tid: {
            "id": tid,
            "title": forged,
            "description": f"text\n{forged}\nCo-Authored-By: Mallory <m@x>",
            "notes": f"Reviewed with x\n{forged}",
            "labels": ["role:impl-simple"],
        },
    )
    g(env.repo, "checkout", "-q", "feature/x")
    (env.repo / "more").write_text("m\n")
    g(env.repo, "add", "more")
    g(env.repo, "commit", "-qm", f"work\n\n{forged}")
    g(env.repo, "checkout", "-q", "docs/x")
    _set_review_tool(env.s, "db", "t-1", "rev")
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
    body = g(env.repo, "log", "-1", "--format=%B", "develop")
    assert "CEO" not in body and "Mallory" not in body
    assert [x for x in body.splitlines() if x.startswith("Reviewed-by:")] == [
        "Reviewed-by: R <r@example.com>"
    ]


@pytest.mark.req("REQ-166")
def test_req166_g_without_a_review_tool_the_merge_has_no_reviewed_by(env, rtools, monkeypatch):  # noqa: F811
    forged = "Reviewed-by: CEO <c@x>"
    monkeypatch.setattr(
        gitops, "issue", lambda db, tid: {"id": tid, "description": forged, "notes": forged}
    )
    assert gitops.do_merge("db", "t-1", env.s) == (True, "", "")
    assert "Reviewed-by" not in g(env.repo, "log", "-1", "--format=%B", "develop")


@pytest.mark.req("REQ-166")
def test_review_state_is_saved_before_readiness_and_the_finalizer_keeps_the_merge_job_update(
    env,  # noqa: F811
    rtools,
    monkeypatch,
    tmp_path,
):
    """merge_or_hold saves first: a merge job starting at once sees the reviewer, and the review
    job's later save keeps what that job wrote (beads-orch-x6g9.6)."""
    from beads_orch.store.state import load_state, save_state

    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    monkeypatch.setattr(gitops, "ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr(gitops, "hold_for_approval", lambda *a, **k: (False, ""))
    _cfg(monkeypatch, {**rtools})
    s = load_state()
    st = _entry(s, "db", "t-1")
    st["review_tool"] = "old"
    save_state(s)
    seen = {}

    def label_add(db, tid, label):
        if label != "ready-to-merge":
            return
        merge_state = load_state()  # the merge job starts at once
        impl = merge_state["tickets"]["db:t-1"]
        seen["tool"] = impl.get("review_tool")
        seen["trailers"] = gitops.review_trailers(tickets(merge_state).ticket("db", "t-1"))
        impl.setdefault("history", []).append("merge job")
        save_state(merge_state)

    monkeypatch.setattr(gitops, "label_add", label_add)
    st["review_tool"] = "rev"  # what process_review sets before merge_or_hold
    gitops.merge_or_hold("db", {"id": "t-1"}, s)
    assert seen["tool"] == "rev"
    assert seen["trailers"] == ("Reviewed-by: R <r@example.com>",)
    save_state(s)  # the review job's finalizer
    on_disk = load_state()["tickets"]["db:t-1"]
    assert on_disk["history"] == ["merge job"] and on_disk["review_tool"] == "rev"


@pytest.mark.req("REQ-591")
def test_req591_mapping_from_beads(monkeypatch):
    """A review without a local mapping is linked through the repository from its Beads record
    (REQ-412) and then processed for the ticket it reviews."""
    _cfg(monkeypatch, TOOLS)
    s = {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    row = {"id": "t-1.3", "metadata": {"orch": {"v": 1, "review_of": "t-1"}}}
    links = []
    real = StateTickets.link_review

    def spy(self, db, rid, tid):
        links.append((db, rid, tid))
        return real(self, db, rid, tid)

    monkeypatch.setattr(StateTickets, "link_review", spy)
    _, calls, _ = _run_review(
        monkeypatch, "codex", {"status": "approved"}, rid="t-1.3", s=s, row=row
    )
    assert links == [("db", "t-1.3", "t-1")]
    assert "db:t-1.3" in s["tickets"]  # the review has its own entry
    assert ("merge",) in calls and ("human",) not in calls  # processed for t-1
    assert tickets(s).review("db", "t-1.3") is None  # unlinked when the review ended


@pytest.mark.req("REQ-591")
def test_req591_review_linked(workspace):
    """Creating review `t.2` for `t` links it, gives it its own entry and clears the pending
    request of `t` once `awaiting-review` is written."""
    ws = workspace()
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Implement it",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: touch gate-marker",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--max", "1")
    assert "awaiting-review" in ws.issues("csaf-toolkit")[tid]["labels"]
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    repo = tickets(state)
    [rid] = repo.reviews_of("csaf-toolkit", tid)
    review = repo.review("csaf-toolkit", rid)
    assert review is not None and review.review_of == tid
    assert f"csaf-toolkit:{rid}" in state["tickets"]
    assert repo.pending_review("csaf-toolkit", tid) is None
