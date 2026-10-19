"""REQ-126, REQ-129, REQ-131 and REQ-135: policy merge decisions and guarded labels, end to end.

The fixture workspace runs the real `orch` with the fake agent and the fake `bd`. Where a case
needs a fault inside the orch process (a git call that times out, `approval.decide` raising, a
`merge_into` recorder) a plugin file in the workspace patches it, as in tests/integration/
test_extending.py. The plugin only records and injects faults; every decision is orch's own.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.conftest import PROC_DEADLINE, SRC
from tests.e2e.test_flow import (
    _OutputWatcher,
    _send_interrupt,
    _start_orch_bg,
    _wait_state_exists,
)
from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _configure,
    _git,
    _plan,
    _rev,
    _state,
)

PLUGIN = """
import json
import os
import subprocess

from beads_orch import approval, gitops, hooks, util

LOG = os.environ.get("PROBE_LOG")
NOTES = os.environ.get("PROBE_NOTES")


def rec(kind, **kw):
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"kind": kind, **kw}) + "\\n")


@hooks.on("notify")
def record(text, title):
    if NOTES:
        with open(NOTES, "a", encoding="utf-8") as f:
            f.write(json.dumps({"text": text, "title": title}) + "\\n")


_sh = util.sh


def sh(cmd, *a, **k):
    if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "git":
        rec("git", argv=list(cmd[1:]))
    return _sh(cmd, *a, **k)


util.sh = sh

_merge_into = gitops.merge_into


def merge_into(*a, **k):
    rec("merge_into", args=[str(x) for x in a])
    return _merge_into(*a, **k)


gitops.merge_into = merge_into

FAULT = os.environ.get("PROBE_FAULT", "")
if FAULT == "diff-timeout":
    _git_fn = approval.git

    def git(*a, **k):
        if a and a[0] == "diff":
            rec("diff-timeout")
            raise subprocess.TimeoutExpired(["git", *a], 60)
        return _git_fn(*a, **k)

    approval.git = git
elif FAULT == "bd-fails":
    _bd = approval.bd

    def bd(*a, **k):
        old = os.environ.get("FAKE_BD_FAIL")
        os.environ["FAKE_BD_FAIL"] = "show"
        try:
            return _bd(*a, **k)
        finally:
            if old is None:
                os.environ.pop("FAKE_BD_FAIL", None)
            else:
                os.environ["FAKE_BD_FAIL"] = old

    approval.bd = bd
elif FAULT == "decide-raises":

    def decide(*a, **k):
        rec("decide")
        raise KeyError("boom")

    approval.decide = decide
"""

REMOVE_LABEL_HOOK = (
    "import subprocess\n"
    "subprocess.run(['bd', 'label', 'remove', tid, 'security-sensitive'],\n"
    "               check=True, capture_output=True)\n"
)

# 399 code lines + 1 manifest line: diff-size 16, untested-code 10, dependency-manifest 20 = 46
REWORK_HOOK = (
    "import os\n"
    "os.makedirs('src', exist_ok=True)\n"
    "open('src/app.py', 'w').write(''.join(f'v{i} = {i}\\n' for i in range(399)))\n"
    "open('pyproject.toml', 'w').write('[project]\\n')\n"
)

BD_WRITES = {
    "create",
    "update",
    "close",
    "reopen",
    "label",
    "comment",
    "comments",
    "supersede",
    "dep",
    "remember",
    "forget",
    "delete",
}


def _setup(workspace, tmp_path, monkeypatch, approval='"policy"', table="", integration=False):
    ws = workspace(plugin_files=["plugins/p.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "p.py").write_text(PLUGIN, encoding="utf-8")
    monkeypatch.setenv("PROBE_LOG", str(tmp_path / "probe.jsonl"))
    monkeypatch.setenv("PROBE_NOTES", str(tmp_path / "notes.jsonl"))
    if integration:
        # `add_change` runs `git add .` after bd has written its store into the repo
        exclude = ws.root / REPO / ".git" / "info" / "exclude"
        exclude.write_text(exclude.read_text(encoding="utf-8") + ".beads/\n", encoding="utf-8")
        _configure(ws, approval=True)
    _set_mode(ws, approval, table)
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Policy", repo="sys")
    return ws


def _set_mode(ws, value, table=""):
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    head, sep, rest = text.partition("[repos.csaf-toolkit]\n")
    rest, n = re.subn(r"require_approval = .*\n", f"require_approval = {value}\n", rest, count=1)
    assert sep and n == 1
    toml.write_text(head + sep + rest + table, encoding="utf-8")


def _ticket(ws, title, labels="role:impl-simple", extra=""):
    return ws.bd(REPO, "create", title, "-t", "task", "-l", labels, "-d", f"TEST: true{extra}")[
        "id"
    ]


def _hook(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return f"\nFAKE_HOOK: {path}"


def _passes(ws, n=3):
    out = ""
    for _ in range(n):
        out += ws.orch("run", "--once")
    return out


def _probe_rows(tmp_path, kind=None):
    path = tmp_path / "probe.jsonl"
    if not path.exists():
        return []
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if kind is None or r["kind"] == kind]


def _merges(tmp_path):
    """merge_into calls for the repo under test (the system repo merges on its own rules)."""
    return [r for r in _probe_rows(tmp_path, "merge_into") if r["args"][0] == REPO]


def _notes(tmp_path):
    path = tmp_path / "notes.jsonl"
    if not path.exists():
        return []
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if r["title"] == "Ready to merge"]


def _entry(ws, tid):
    return _state(ws)["tickets"][f"{REPO}:{tid}"]


def _orch_rc(ws, *args):
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=PROC_DEADLINE,
    )
    return r.returncode, r.stdout + r.stderr


def _line(out, text):
    """The log lines that end with `text` (orch prefixes every line with a time stamp)."""
    return [x for x in out.splitlines() if x.endswith(text)]


def _drop_branch(ws, tid):
    repo = ws.root / REPO
    for name in _git(ws, "branch", "--list", f"*{tid}*", "--format=%(refname:short)").split():
        _git(ws, "worktree", "prune")
        wts = _git(ws, "worktree", "list", "--porcelain")
        for block in wts.split("\n\n"):
            if f"branch refs/heads/{name}" in block:
                path = block.splitlines()[0].split(" ", 1)[1]
                subprocess.run(["git", "worktree", "remove", "--force", path], cwd=repo, check=True)
        _git(ws, "branch", "-D", name)


# ------------------------------------------------------------------ REQ-126


@pytest.mark.parametrize("value", ['"sometimes"', '"true"', "1", "0", '""'])
def test_req126_a_an_invalid_require_approval_exits_2_before_any_bd_write(
    workspace, tmp_path, monkeypatch, value
):
    ws = _setup(workspace, tmp_path, monkeypatch, approval="true")
    _ticket(ws, "Update readme")
    _set_mode(ws, value)
    bd_log = tmp_path / "bd.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(bd_log))
    code, out = _orch_rc(ws, "run", "--once")
    assert code == 2, out
    assert "require_approval" in out and repr(eval(value)) in out  # noqa: S307 - own literal
    rows = [json.loads(x) for x in bd_log.read_text().splitlines()] if bd_log.exists() else []
    assert [r["argv"] for r in rows if r["argv"] and r["argv"][0] in BD_WRITES] == []


def test_req126_c_an_invalid_file_written_while_polling_keeps_the_old_mode(
    workspace, tmp_path, monkeypatch
):
    ws = _setup(workspace, tmp_path, monkeypatch)
    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    try:
        _wait_state_exists(ws)
        toml = ws.sys / "orch.toml"
        # 0 is falsy: a loader without the check would read it as `false` and merge at once
        _set_mode(ws, "0")
        out.wait_for("config reload failed")
        tid = _ticket(ws, "Update readme", "role:impl-simple,security-sensitive")
        deadline = time.monotonic() + PROC_DEADLINE
        while "ready-to-merge" not in ws.issues(REPO)[tid]["labels"]:
            assert time.monotonic() < deadline, out.text()
            assert ws.issues(REPO)[tid]["status"] != "closed", out.text()
            time.sleep(0.2)
        assert toml.read_text(encoding="utf-8").count("require_approval = 0") == 1
    finally:
        _send_interrupt(p)
        p.wait(timeout=PROC_DEADLINE)
    text = out.text() + out.err_text()
    assert "config reload failed" in text and "require_approval" in text
    assert "config reloaded" not in text
    assert (
        f"{tid}: ready to merge, waiting for approval (score 40/40; rules: label:security" in text
    )
    assert ws.issues(REPO)[tid]["status"] != "closed"
    assert _merges(tmp_path) == []


@pytest.mark.parametrize("mode", ["true", "false"])
def test_req126_d_bool_modes_behave_as_before_and_leave_no_policy_trace(
    workspace, tmp_path, monkeypatch, mode
):
    ws = _setup(workspace, tmp_path, monkeypatch, approval=mode)
    tid = _ticket(ws, "Update readme")
    out = _passes(ws, 4)
    if mode == "true":
        assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
        assert _line(out, f"{tid}: ready to merge, waiting for approval")
        assert not [x for x in out.splitlines() if "(score" in x]
        sent = _notes(tmp_path)
        assert [(n["title"], n["text"]) for n in sent] == [
            ("Ready to merge", f"{tid} ({REPO}): Update readme\n→ orch approve {tid}")
        ]
        out += ws.orch("approve", tid)
    else:
        assert _notes(tmp_path) == []
        assert "waiting for approval" not in out
    assert f"{tid}: merged into {REPO}/develop" in out
    assert ws.issues(REPO)[tid]["status"] == "closed"
    assert "merged automatically" not in out
    gits = _probe_rows(tmp_path, "git")
    assert gits, "the git probe recorded nothing"
    assert not [g for g in gits if "--numstat" in g["argv"]]
    entry = _entry(ws, tid)
    assert "approval" not in entry and "approval_summary" not in entry
    assert not [k for t in _state(ws)["tickets"].values() for k in t if k.startswith("approval")]


def test_req126_e_require_approval_is_read_only_in_mode_and_config_validation():
    src = SRC / "beads_orch"
    allowed = {"approval.py": {"mode"}, "config.py": {"_check_approval"}}
    seen: dict[str, set[str]] = {}
    for path in sorted(src.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                first = node.body[0] if node.body else None
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    docstrings.add(id(first.value))
        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node

        def owner(node, parents=parents):
            while node in parents:
                node = parents[node]
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    return node.name
            return "<module>"

        for node in ast.walk(tree):
            hit = (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and "require_approval" in node.value
                and id(node) not in docstrings
            ) or (isinstance(node, ast.Attribute) and node.attr == "require_approval")
            if hit:
                seen.setdefault(path.name, set()).add(owner(node))
    assert seen == allowed, seen


# ------------------------------------------------------------------ REQ-129


@pytest.mark.parametrize("fault", ["branch-deleted", "bd-fails", "diff-timeout"])
def test_req129_a_unavailable_inputs_hold_the_unit_and_notify_once(
    workspace, tmp_path, monkeypatch, fault
):
    ws = _setup(workspace, tmp_path, monkeypatch, approval="true")
    tid = _ticket(ws, "Update readme")
    _passes(ws, 3)  # held under `true`, no decision stored yet
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    assert "approval" not in _entry(ws, tid)
    before = len(_notes(tmp_path))
    develop = _rev(ws, "develop")
    if fault == "branch-deleted":
        _drop_branch(ws, tid)
    else:
        monkeypatch.setenv("PROBE_FAULT", fault)
    _set_mode(ws, '"policy"')

    out = ws.orch("run", "--once")
    reason = {
        "branch-deleted": "branch feature/",
        "bd-fails": "bd failed",
        "diff-timeout": "git diff failed",
    }[fault]
    e = _entry(ws, tid)["approval"]
    assert e["human"] is True and e["score"] is None
    assert e["rules"] and e["rules"][0].startswith("inputs-unavailable:" + reason)
    assert _line(
        out, f"{tid}: ready to merge, waiting for approval (score unavailable: {e['error']})"
    )
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    assert ws.issues(REPO)[tid]["status"] != "closed"
    assert f"{tid}" in ws.orch("status").split("Ready to merge:")[1].splitlines()[0]
    assert _merges(tmp_path) == []
    assert _rev(ws, "develop") == develop
    assert len(_notes(tmp_path)) == before + 1

    again = _passes(ws, 2)  # a second poll: no second notification, no second line
    assert len(_notes(tmp_path)) == before + 1
    assert "waiting for approval" not in again
    assert _merges(tmp_path) == []
    assert _rev(ws, "develop") == develop
    if fault == "diff-timeout":
        assert _probe_rows(tmp_path, "diff-timeout")


def test_req129_b_a_decide_error_holds_the_unit_and_the_loop_goes_on(
    workspace, tmp_path, monkeypatch
):
    monkeypatch.setenv("PROBE_FAULT", "decide-raises")
    ws = _setup(workspace, tmp_path, monkeypatch)
    first = _ticket(ws, "Update readme")
    second = _ticket(ws, "Another readme")
    develop = _rev(ws, "develop")
    out = _passes(ws, 8)
    for tid in (first, second):
        assert _line(
            out,
            f"{tid}: ready to merge, waiting for approval "
            "(score unavailable: internal error KeyError)",
        ), out
        e = _entry(ws, tid)["approval"]
        assert e["human"] is True and e["score"] is None and e["error"] == "internal error KeyError"
        assert e["rules"] == ["inputs-unavailable:internal error KeyError"]
        issue = ws.issues(REPO)[tid]
        assert issue["status"] != "closed" and "ready-to-merge" in issue["labels"]
    assert _probe_rows(tmp_path, "decide")
    assert _merges(tmp_path) == []
    assert _rev(ws, "develop") == develop
    assert "merged automatically" not in out


def test_req129_d_a_held_unit_stays_held_when_threshold_and_labels_change(
    workspace, tmp_path, monkeypatch
):
    ws = _setup(workspace, tmp_path, monkeypatch)
    tid = _ticket(ws, "Heavy change", extra=_hook(tmp_path, "rework.py", REWORK_HOOK))
    out = _passes(ws, 4)
    assert _line(out, f"{tid}: ready to merge, waiting for approval (score 46/40; rules: none)"), (
        out
    )
    assert _entry(ws, tid)["approval"]["human"] is True
    develop = _rev(ws, "develop")
    _set_mode(
        ws,
        '"policy"',
        "\n[repos.csaf-toolkit.approval]\nthreshold = 100\nlabels = []\n",
    )
    out = _passes(ws, 4)
    issue = ws.issues(REPO)[tid]
    assert issue["status"] != "closed" and "ready-to-merge" in issue["labels"], out
    assert "merged automatically" not in out and "merged into" not in out
    assert _merges(tmp_path) == []
    assert _rev(ws, "develop") == develop
    approved = ws.orch("approve", tid)
    assert f"{tid}: merged into {REPO}/develop" in approved
    assert "merged automatically" not in approved
    assert ws.issues(REPO)[tid]["status"] == "closed"
    assert _rev(ws, "develop") != develop


# ------------------------------------------------------------------ REQ-131


def test_req131_a_an_implementer_cannot_drop_a_policy_label_from_its_ticket(
    workspace, tmp_path, monkeypatch
):
    ws = _setup(workspace, tmp_path, monkeypatch)
    hook = _hook(tmp_path, "rm.py", REMOVE_LABEL_HOOK)
    tid = _ticket(ws, "Update readme", "role:impl-simple,security-sensitive", hook)
    develop = _rev(ws, "develop")
    out = _passes(ws, 4)
    assert f"{tid}: Agent changed removed label 'security-sensitive'; orch restored them" in out
    issue = ws.issues(REPO)[tid]
    assert "security-sensitive" in issue["labels"] and "ready-to-merge" in issue["labels"]
    assert _line(
        out,
        f"{tid}: ready to merge, waiting for approval (score 40/40; rules: label:security-sensitive)",
    )
    assert _entry(ws, tid)["approval"]["rules"] == ["label:security-sensitive"]
    assert issue["status"] != "closed" and _rev(ws, "develop") == develop
    assert _merges(tmp_path) == []


def test_req131_a_a_replan_run_cannot_drop_a_policy_label_from_its_ticket(
    workspace, tmp_path, monkeypatch
):
    ws = _setup(workspace, tmp_path, monkeypatch)
    hook = _hook(tmp_path, "rm.py", REMOVE_LABEL_HOOK)
    tid = _ticket(ws, "Rework the export", "role:replan,security-sensitive", hook)
    out = ws.orch("run", "--once")
    assert f"{tid}: Agent changed removed label 'security-sensitive'; orch restored them" in out
    assert "security-sensitive" in ws.issues(REPO)[tid]["labels"]


@pytest.mark.parametrize("mode", ["true", "false"])
def test_req131_b_bool_modes_guard_what_they_guarded_before(workspace, tmp_path, monkeypatch, mode):
    ws = _setup(workspace, tmp_path, monkeypatch, approval=mode)
    hook = _hook(tmp_path, "rm.py", REMOVE_LABEL_HOOK)
    tid = _ticket(ws, "Update readme", "role:impl-simple,security-sensitive", hook)
    out = _passes(ws, 4)
    assert "removed label 'security-sensitive'" not in out and "orch restored" not in out
    issue = ws.issues(REPO)[tid]
    assert "security-sensitive" not in issue["labels"]
    assert "rules:" not in out
    if mode == "true":
        assert "ready-to-merge" in issue["labels"] and issue["status"] != "closed"
    else:
        assert issue["status"] == "closed"


def _sibling_change(ws, tmp_path):
    """A planned change: member A (`security-sensitive`, runs first) and B, whose run removes A's label."""
    _plan(ws)
    ws.orch("run", "--max", "1")  # the planner creates the member tickets
    members = sorted(i for i, x in ws.issues(REPO).items() if x["title"].startswith("Implement"))
    assert len(members) >= 2
    a, b = members[:2]
    hook = tmp_path / "rm_sibling.py"
    hook.write_text(
        "import subprocess\n"
        f"subprocess.run(['bd', 'label', 'remove', {a!r}, 'security-sensitive'],\n"
        "               check=True, capture_output=True)\n",
        encoding="utf-8",
    )
    path = ws.root / REPO / ".beads" / "db.json"
    store = json.loads(path.read_text(encoding="utf-8"))
    store["i"][a]["labels"].append("security-sensitive")
    for i, x in store["i"].items():
        if i in members:
            x["priority"] = 3
    store["i"][a]["priority"] = 0
    store["i"][b]["priority"] = 1
    store["i"][b]["description"] += f"\nFAKE_HOOK: {hook}"
    path.write_text(json.dumps(store), encoding="utf-8")
    return a, b


def _state_seen(ws):
    return {
        k: v["policy_labels_seen"]
        for k, v in _state(ws)["tickets"].items()
        if "policy_labels_seen" in v
    }


def test_req131_c_a_sibling_run_cannot_drop_a_policy_label_from_the_change(
    workspace, tmp_path, monkeypatch
):
    ws = _setup(workspace, tmp_path, monkeypatch, integration=True)
    a, _b = _sibling_change(ws, tmp_path)
    develop = _rev(ws, "develop")
    out = ""
    for _ in range(30):
        out += ws.orch("run", "--once")
        epic = ws.issues(REPO).get(_state(ws)["specs"][KEY].get("epic") or "")
        if epic and "ready-to-merge" in epic["labels"]:
            break
    eid = epic["id"]
    assert "security-sensitive" not in ws.issues(REPO)[a]["labels"]
    assert _entry(ws, a)["policy_labels_seen"] == ["security-sensitive"]
    approval = _entry(ws, eid)["approval"]
    assert "label:security-sensitive (seen)" in approval["rules"] and approval["human"] is True
    merges = len(_merges(tmp_path))
    _passes(ws, 3)
    assert "ready-to-merge" in ws.issues(REPO)[eid]["labels"]
    assert len(_merges(tmp_path)) == merges
    assert not [m for m in _merges(tmp_path) if m["args"][2] == "develop"]
    assert _rev(ws, "develop") == develop and ws.issues(REPO)[eid]["status"] != "closed"
    assert [
        x for x in out.splitlines() if f"{eid}: " in x and "label:security-sensitive (seen)" in x
    ]
    merged = ws.orch("approve", eid)
    assert f"{eid}: change {BRANCH} merged into {REPO}/develop" in merged
    assert ws.issues(REPO)[eid]["status"] == "closed"
    assert _rev(ws, "develop") != develop


def _commit_on_branch(ws, tid, name="extra.txt"):
    """Land one more commit on the ticket's branch, in the worktree that has it checked out."""
    (branch,) = _git(ws, "branch", "--list", f"*{tid}*", "--format=%(refname:short)").split()
    for block in _git(ws, "worktree", "list", "--porcelain").split("\n\n"):
        if f"branch refs/heads/{branch}" in block:
            path = block.splitlines()[0].split(" ", 1)[1]
            (Path(path) / name).write_text("more\n", encoding="utf-8")
            for args in (("add", name), ("commit", "-qm", "More work")):
                subprocess.run(["git", *args], cwd=path, check=True, capture_output=True)
            return
    raise AssertionError(f"no worktree has {branch}")


def test_req131_c_a_replan_records_the_label_and_a_new_tip_still_waits(
    workspace, tmp_path, monkeypatch
):
    ws = _setup(workspace, tmp_path, monkeypatch)
    tid = _ticket(ws, "Rework the export", "role:replan,security-sensitive")
    ws.orch("run", "--once")
    assert _entry(ws, tid)["policy_labels_seen"] == ["security-sensitive"]
    # outside any guarded run: the label goes away and a new commit lands on the branch
    ws.bd(REPO, "label", "remove", tid, "security-sensitive")
    assert "security-sensitive" not in ws.issues(REPO)[tid]["labels"]
    _commit_on_branch(ws, tid)
    # the unit is sent through the merge decision again: a new tip invalidates the stored one
    ws.bd(REPO, "label", "remove", tid, "ready-to-merge")
    ws.bd(REPO, "label", "remove", tid, "role:impl-complex")
    ws.bd(REPO, "label", "add", tid, "role:impl-simple")
    ws.bd(REPO, "update", tid, "--status", "open")
    out = _passes(ws, 4)
    assert [
        x for x in out.splitlines() if f"{tid}: " in x and "label:security-sensitive (seen)" in x
    ]
    entry = _entry(ws, tid)
    assert entry["policy_labels_seen"] == ["security-sensitive"]
    assert entry["approval"]["human"] is True
    assert entry["approval"]["rules"] == ["label:security-sensitive (seen)"]
    assert [list(c) for c in entry["approval"]["contributions"]] == [["labels", 40]]
    assert ws.issues(REPO)[tid]["status"] != "closed" and _merges(tmp_path) == []


@pytest.mark.parametrize("mode", ["true", "false"])
def test_req131_c_bool_modes_never_record_seen_labels(workspace, tmp_path, monkeypatch, mode):
    ws = _setup(workspace, tmp_path, monkeypatch, integration=True)
    _set_mode(ws, mode)
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Bool mode", repo="sys")
    plain = _ticket(ws, "Update readme")
    held = _ticket(ws, "Second readme", "role:impl-simple,security-sensitive")
    a, _b = _sibling_change(ws, tmp_path)
    for _ in range(40):
        ws.orch("run", "--once")
        epic = ws.issues(REPO).get(_state(ws)["specs"][KEY].get("epic") or "")
        if epic and ("ready-to-merge" in epic["labels"] or epic["status"] == "closed"):
            break
    eid = _state(ws)["specs"][KEY]["epic"]
    if mode == "true":
        assert "ready-to-merge" in ws.issues(REPO)[eid]["labels"]
        ws.orch("approve", eid, held)
    assert ws.issues(REPO)[eid]["status"] == "closed"
    assert ws.issues(REPO)[held]["status"] == "closed"
    assert "security-sensitive" not in ws.issues(REPO)[a]["labels"]
    tickets = _state(ws)["tickets"]
    assert not [k for k, t in tickets.items() if "policy_labels_seen" in t]
    assert not [k for t in tickets.values() for k in t if k.startswith("approval")]
    assert plain and "rules:" not in ws.orch("run", "--once")


# ------------------------------------------------------------------ REQ-135


def _tip_is_merged(ws, tip, db_branch="develop"):
    r = subprocess.run(
        ["git", "merge-base", "--is-ancestor", tip, db_branch],
        cwd=ws.root / REPO,
    )
    return r.returncode == 0


def _run_change(ws):
    out = ""
    for _ in range(30):
        out += ws.orch("run", "--once")
        if _state(ws)["specs"][KEY].get("done"):
            break
    return out


def test_req135_a_automatic_merges_log_the_score_after_the_merge_line(
    workspace, tmp_path, monkeypatch
):
    ws = _setup(workspace, tmp_path, monkeypatch, integration=True)
    tid = _ticket(ws, "Update readme")
    out = _passes(ws, 4)
    merged = out.index(f"{tid}: merged into {REPO}/develop")
    assert out.index(f"{tid}: merged automatically, score 0 < 40") > merged
    assert ws.issues(REPO)[tid]["status"] == "closed"

    _plan(ws)
    out = _run_change(ws)
    eid = _state(ws)["specs"][KEY]["epic"]
    assert _state(ws)["specs"][KEY]["change_merge"] == "merged", out
    score = _entry(ws, eid)["approval"]["score"]
    assert f"{eid}: merged automatically, score {score} < 40" in out
    merged = f"{eid}: change {BRANCH} merged into {REPO}/develop"
    assert out.index(merged) < out.index(f"{eid}: merged automatically")
    assert not [x for x in out.splitlines() if "waiting for approval" in x]


def test_req135_b_a_waiting_unit_logs_its_rules_and_approve_merges_without_the_auto_line(
    workspace, tmp_path, monkeypatch
):
    ws = _setup(workspace, tmp_path, monkeypatch)
    tid = _ticket(ws, "Update readme", "role:impl-simple,security-sensitive")
    out = _passes(ws, 4)
    assert _line(
        out,
        f"{tid}: ready to merge, waiting for approval (score 40/40; rules: label:security-sensitive)",
    )
    assert f"merged into {REPO}/develop" not in out and "merged automatically" not in out
    approved = ws.orch("approve", tid)
    assert f"{tid}: merged into {REPO}/develop" in approved
    assert "merged automatically" not in approved
    assert ws.issues(REPO)[tid]["status"] == "closed"


def test_req135_c_the_decision_stays_in_state_after_each_merge(workspace, tmp_path, monkeypatch):
    ws = _setup(workspace, tmp_path, monkeypatch, integration=True)
    auto = _ticket(ws, "Update readme")
    held = _ticket(ws, "Second readme", "role:impl-simple,security-sensitive")
    _passes(ws, 8)
    assert ws.issues(REPO)[auto]["status"] == "closed"
    ws.orch("approve", held)
    assert ws.issues(REPO)[held]["status"] == "closed"
    _plan(ws)
    _run_change(ws)
    eid = _state(ws)["specs"][KEY]["epic"]
    for tid, human in ((auto, False), (held, True), (eid, False)):
        assert ws.issues(REPO)[tid]["status"] == "closed"
        a = _entry(ws, tid)["approval"]
        assert a["v"] == 1 and a["human"] is human
        tip = a["fingerprint"]["tip"]
        assert re.fullmatch(r"[0-9a-f]{40,64}", tip)
        assert _tip_is_merged(ws, tip), (tid, a)
