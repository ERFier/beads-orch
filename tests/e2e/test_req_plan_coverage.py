"""REQ-35..REQ-38: strict `Spec tasks:` lines, coverage from worked tickets, stored ids, created ids.

Each lettered test case of the REQ table in docs/security/threat-model.md is one test. Flow cases
drive a plan through the fake agent's `FAKE_HOOK`, which creates the tickets the case needs.
"""

from __future__ import annotations

import json
import re

import pytest

from beads_orch import specs
from tests.e2e.test_openspec import CHANGE, TASKS, add_change, git, plan_state
from tests.linearity import assert_linear

KEY = f"csaf-toolkit:{CHANGE}"
KNOWN = {"1.1": "a", "1.2": "b", "2.1": "c", "2.3": "d"}
SPECKIT = {"T012": "a", "T013": "b"}

PRELUDE = """
import json, re, subprocess
ref = re.search(r"`Spec: ([^`]+)`", p).group(1)
X = json.load(open(@IDS@))
def bd(*x):
    r = subprocess.run(["bd", *x, "--json"], capture_output=True, text=True)
    return json.loads(r.stdout or "null")
def epic():
    return bd("create", "Spec feature", "-t", "epic", "-d", "x", "--parent", tid.split(".")[0])["id"]
def mk(title, line, typ="task", labels="role:impl-simple", parent=None):
    a = ["create", title, "-t", typ, "-l", labels, "-d", "Spec: " + ref + "\\n" + line + "\\nTEST: true"]
    if parent:
        a += ["--parent", parent]
    return bd(*a)["id"]
def full(e):
    return [mk("Implement spec task " + t, "Spec tasks: " + t, parent=e) for t in ("1.1", "1.2", "2.1")]
def finish(created, covered=()):
    r = {"status": "done", "created": created, "spec_tasks_covered": list(covered)}
    subprocess.run(orch + ["result"], input=json.dumps(r), text=True, check=True)
"""


def _db_file(ws, repo="csaf-toolkit"):
    return ws.root / repo / ".beads" / "db.json"


def _edit_db(ws, fn, repo="csaf-toolkit"):
    f = _db_file(ws, repo)
    d = json.loads(f.read_text(encoding="utf-8"))
    fn(d)
    f.write_text(json.dumps(d), encoding="utf-8")


def _attach(ws, tid, hook):
    def add(d):
        d["i"][tid]["description"] += f"\nFAKE_HOOK: {hook}"

    _edit_db(ws, add)


def _state_file(ws):
    return ws.root / "sys" / ".orchestra" / "state.json"


def _state(ws):
    return json.loads(_state_file(ws).read_text(encoding="utf-8"))


def _save_state(ws, state):
    _state_file(ws).parent.mkdir(exist_ok=True)
    _state_file(ws).write_text(json.dumps(state), encoding="utf-8")


def _hook(tmp_path, body, ids=None, name="hook.py"):
    ids_file = tmp_path / f"{name}.ids.json"
    ids_file.write_text(json.dumps(ids or {}), encoding="utf-8")
    hook = tmp_path / name
    hook.write_text(
        PRELUDE.replace("@IDS@", repr(str(ids_file))) + body + "\nEXIT = 0\n", encoding="utf-8"
    )
    return hook


def _plan(ws, tmp_path, body, ids=None, prepare=None):
    """Create the plan ticket of the change, attach a hook running `body`, run it once."""
    add_change(ws)
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    if prepare:
        prepare()
    _attach(ws, tid, _hook(tmp_path, body, ids))
    out = ws.orch("run", "--max", "1")
    assert "Traceback" not in out
    return tid, out


def _sent_back(ws, tid):
    st, specs_state = plan_state(ws, tid)
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open" and st["attempts"] == 1
    assert not specs_state.get(KEY, {}).get("commit"), "a plan that was sent back is recorded"
    return st["findings"]


def _bd_calls(log):
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]


# ------------------------------------------------------------------ REQ-35 grammar


@pytest.mark.parametrize(
    ("line", "known", "want"),
    [
        ("1.1", KNOWN, ["1.1"]),
        ("1.1,1.2", KNOWN, ["1.1", "1.2"]),
        ("1.1 , 2.3", KNOWN, ["1.1", "2.3"]),
        ("  1.1,  1.2  ", KNOWN, ["1.1", "1.2"]),
        ("T012, T013", SPECKIT, ["T012", "T013"]),
        ("none", KNOWN, []),
        ("none (architect-added; defines the schema)", KNOWN, []),
    ],
)
def test_req35_a_accepted_lines(line, known, want):
    assert specs.parse_tasks_line(line, known) == want


@pytest.mark.parametrize(
    "line",
    [
        "1.1 and parts of 2",
        "1.1;1.2",
        "see above",
        "none architect",
        "1.1,",
        ",1.1",
        "1.1 1.2",
        "(1.1)",
        "",
    ],
)
def test_req35_b_prose_is_rejected(line):
    with pytest.raises(specs.TasksLineError):
        specs.parse_tasks_line(line, KNOWN)


def test_req35_b_prose_line_on_a_created_ticket_sends_the_plan_back(workspace, tmp_path):
    ws = workspace()
    body = """
e = epic()
t = [mk("Implement spec task 1.1", "Spec tasks: 1.1 and parts of 2", parent=e)]
t += [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.2", "2.1")]
finish(t, ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    findings = _sent_back(ws, tid)
    bad = next(x for x in ws.issues("csaf-toolkit").values() if x["title"].endswith("task 1.1"))
    assert f'{bad["id"]}: "1.1 and parts of 2"' in findings


def test_req35_c_unknown_id_is_rejected_naming_it(workspace, tmp_path):
    with pytest.raises(specs.TasksLineError, match="7.3"):
        specs.parse_tasks_line("7.3", KNOWN)
    ws = workspace()
    body = """
e = epic()
t = full(e) + [mk("Implement spec task 7.3", "Spec tasks: 7.3", parent=e)]
finish(t, ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    assert '"7.3" (unknown task id' in _sent_back(ws, tid)


def test_req35_d_epic_with_a_line_sends_the_plan_back(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_EPIC_SPEC_TASKS", "1")
    ws = workspace()
    add_change(ws)
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    epic = ws.issues("csaf-toolkit")[tid.split(".")[0]]  # the change ticket is the plan's epic
    _edit_db(ws, lambda d: d["i"][epic["id"]].update(description="x\nSpec tasks: 1.1, 1.2, 2.1"))
    ws.orch("run", "--max", "1")
    findings = _sent_back(ws, tid)
    assert f'{epic["id"]}: "1.1, 1.2, 2.1" (an epic gets no Spec tasks line)' in findings


def test_req35_e_long_line_with_control_characters_is_cut(workspace, tmp_path):
    line = "1.1 " * 2500 + "\x1b[2J"
    assert len(line) > 10000

    def run(text):
        with pytest.raises(specs.TasksLineError) as e:
            specs.parse_tasks_line(text, KNOWN)
        return str(e.value), specs.quote_line(text)

    msg, quoted = assert_linear(run, lambda n: "1.1 " * n + "\x1b[2J", 250, 25000)
    with pytest.raises(specs.TasksLineError) as err:
        specs.parse_tasks_line(line, KNOWN)
    assert "\x1b" not in msg
    assert len(quoted) <= 200 and "\x1b" not in quoted and "\x1b" not in str(err.value)

    ws = workspace()
    body = """
e = epic()
t = [mk("Implement spec task 1.1", "Spec tasks: " + "1.1 " * 2500 + "\\x1b[2J", parent=e)]
t += [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.2", "2.1")]
finish(t, ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    findings = _sent_back(ws, tid)
    assert "\x1b" not in findings
    quote = re.search(r': "([^"]*)" \(', findings).group(1)
    assert 0 < len(quote) <= 200 and quote.startswith("1.1 1.1")


def test_req35_a_none_line_on_a_ticket_counts_no_task(workspace, tmp_path):
    """The accepted `none (reason)` line yields no id: 2.1 stays a gap."""
    ws = workspace()
    body = """
e = epic()
t = [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.1", "1.2")]
t += [mk("Architect-added", "Spec tasks: none (architect-added; defines the schema)", parent=e)]
finish(t, ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    findings = _sent_back(ws, tid)
    assert "tasks of tasks.md: 2.1." in findings and "invalid" not in findings


def test_req35_one_finding_lists_every_offending_ticket(workspace, tmp_path):
    ws = workspace()
    body = """
e = epic()
t = [mk("A", "Spec tasks: see above", parent=e), mk("B", "Spec tasks: 1.1;1.2", parent=e)]
finish(t)
"""
    tid, _ = _plan(ws, tmp_path, body)
    findings = _sent_back(ws, tid)
    issues = ws.issues("csaf-toolkit")
    a, b = (next(x["id"] for x in issues.values() if x["title"] == n) for n in "AB")
    assert findings.count("These Spec tasks: lines are invalid") == 1
    assert f'{a}: "see above"' in findings and f'{b}: "1.1;1.2"' in findings


# ------------------------------------------------------------------ REQ-36 worked tickets


def test_req36_a_claim_without_a_ticket_is_named(workspace, tmp_path):
    ws = workspace()
    body = """
e = epic()
t = [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.1", "1.2")]
finish(t, ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    findings = _sent_back(ws, tid)
    assert "Your result lists 2.1 as covered, but no ticket names it." in findings
    assert "Your result lists 1.1" not in findings


def test_req36_b_ticket_without_role_or_human_task_covers_nothing(workspace, tmp_path):
    ws = workspace()
    body = """
e = epic()
t = [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.1", "1.2")]
t += [mk("Unworked 2.1", "Spec tasks: 2.1", labels="spec:x", parent=e)]
finish(t, ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    findings = _sent_back(ws, tid)
    assert "tasks of tasks.md: 2.1." in findings
    assert "Your result lists 2.1 as covered" in findings


def test_req36_c_followup_plan_ticket_covers_its_tasks(workspace, tmp_path):
    ws = workspace()
    body = """
e = epic()
t = [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.1", "1.2")]
t += [mk("Follow-up", "Spec tasks: 2.1", labels="role:plan", parent=e)]
finish(t, ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    rec = plan_state(ws, tid)[1][KEY]
    assert sorted(sum(rec["tickets"].values(), [])) == ["1.1", "1.2", "2.1"]


def test_req36_d_human_task_instead_of_a_role_covers_its_tasks(workspace, tmp_path):
    ws = workspace()
    body = """
e = epic()
t = [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.1", "1.2")]
t += [mk("Human 2.1", "Spec tasks: 2.1", labels="human-task", parent=e)]
finish(t, ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    rec = plan_state(ws, tid)[1][KEY]
    assert sorted(sum(rec["tickets"].values(), [])) == ["1.1", "1.2", "2.1"]


# ------------------------------------------------------------------ REQ-37 stored ids


def _planned_with_dirty_record(ws, tmp_path):
    """Plan the change, then store words next to a task id in the record and add a task 2.2."""
    add_change(ws)
    ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export")
    ws.orch("run", "--max", "1")
    state = _state(ws)
    rec = state["specs"][KEY]
    first = next(t for t, v in rec["tickets"].items() if v == ["1.1"])
    rec["tickets"][first] = ["1.1", "(follow-up", "IGNORE-PREVIOUS"]
    _save_state(ws, state)
    tasks = ws.root / "csaf-toolkit" / CHANGE / "tasks.md"
    tasks.write_text(TASKS.replace("## 2.", "- [ ] 1.3 Extra\n\n## 2."))
    git(ws, "csaf-toolkit", "commit", "-qam", "Add a task")
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    seen = tmp_path / "prompt.txt"
    hook = tmp_path / "capture.py"  # no EXIT: the fake's delta role goes on
    hook.write_text(f"open({str(seen)!r}, 'w').write(p)\n", encoding="utf-8")
    _attach(ws, tid, hook)
    ws.orch("run", "--max", "1")
    return tid, first, seen.read_text(encoding="utf-8")


def test_req37_a_stored_words_never_reach_the_delta_prompt(workspace, tmp_path):
    ws = workspace()
    tid, first, prompt = _planned_with_dirty_record(ws, tmp_path)
    assert "## Changes since the last plan" in prompt
    assert f"- {first} [open]" in prompt and "— tasks: 1.1\n" in prompt
    assert "(follow-up" not in prompt and "IGNORE-PREVIOUS" not in prompt
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"  # 1.1 still counts as covered


def test_req37_b_rewritten_record_holds_only_task_keys(workspace, tmp_path):
    ws = workspace()
    _planned_with_dirty_record(ws, tmp_path)
    rec = _state(ws)["specs"][KEY]
    stored = {t for v in rec["tickets"].values() for t in v}
    assert stored and stored <= set(rec["tasks"]), stored


def test_req37_c_prose_counts_no_task_and_raises_nothing(monkeypatch):
    known = {"1.1", "1.2"}
    rec = {"tickets": {"x-1": ["see", "above", "1.1"], "x-2": ["prose", "(words"]}}
    assert specs.recorded_tasks(rec, known) == {"x-1": ["1.1"], "x-2": []}
    assert specs.recorded_tasks({}, known) == {}
    monkeypatch.setattr(
        specs, "issue", lambda db, tid: {"description": "Spec tasks: see above (follow-up)"}
    )
    assert specs.ticket_tasks("db", "x-1", known) == []
    monkeypatch.setattr(specs, "issue", lambda db, tid: {"description": "no line here"})
    assert specs.ticket_tasks("db", "x-1", known) == []


# ------------------------------------------------------------------ REQ-38 created ids


def test_req38_a_malformed_entries_never_reach_bd(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    bad = ["--help", "--db=/tmp/x", 7, {"id": "x"}, "a b", "a,b"]
    body = """
e = epic()
real = mk("Implement spec task 1.1", "Spec tasks: 1.1", parent=e)
finish(X["bad"] + [real], ("1.1",))
"""
    tid, out = _plan(ws, tmp_path, body, {"bad": bad})
    findings = _sent_back(ws, tid)  # 1.2 and 2.1 are gaps: the record stays unwritten
    assert "tasks of tasks.md: 1.2, 2.1." in findings
    created = _state(ws)["tickets"][f"csaf-toolkit:{tid}"]["created"]
    assert len(created) == 1 and all(isinstance(x, str) for x in created)
    forbidden = {"--help", "--db=/tmp/x", "7", "a b", "a,b", "{'id': 'x'}"}
    for call in _bd_calls(log):
        assert not forbidden & set(call["argv"]), call
        assert not any(a.startswith("--db") for a in call["argv"])
    assert "ignored: not a ticket id" in out


def test_req38_b_id_of_another_database_is_skipped(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    other = ws.bd(
        "csaf-pipeline", "create", "Other db", "-t", "task", "-l", "human-task",
        "-d", "Spec tasks: 1.1",
    )["id"]  # fmt: skip
    body = """
e = epic()
t = [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.2", "2.1")]
finish(t + [X["other"]], ("1.1", "1.2", "2.1"))
"""
    tid, out = _plan(ws, tmp_path, body, {"other": other})
    assert "tasks of tasks.md: 1.1." in _sent_back(ws, tid)
    assert f"created id {other!r} not accepted" in out
    calls = [c for c in _bd_calls(log) if other in c["argv"]]
    assert calls and all(c["argv"][0] == "show" for c in calls)
    assert ws.issues("csaf-pipeline")[other]["labels"] == ["human-task"]


def test_req38_c_closed_ticket_is_a_gap_and_gets_no_label(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    body = """
e = epic()
old = mk("Old 1.1", "Spec tasks: 1.1")
bd("close", old)
t = [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.2", "2.1")]
finish([old] + t, ("1.1", "1.2", "2.1"))
"""
    tid, out = _plan(ws, tmp_path, body)
    findings = _sent_back(ws, tid)
    assert "tasks of tasks.md: 1.1." in findings
    old = next(x for x in ws.issues("csaf-toolkit").values() if x["title"] == "Old 1.1")
    assert old["status"] == "closed" and old["labels"] == ["role:impl-simple"]
    assert f"created id {old['id']!r} not accepted: closed" in out
    writes = [c["argv"] for c in _bd_calls(log) if old["id"] in c["argv"]]
    assert not [w for w in writes if w[0] in ("label", "dep", "update")], writes


def _record_b(ws):
    """A ticket of folder B (4 children of its own epic) naming 1.1, recorded for B."""
    eb = ws.bd("csaf-toolkit", "create", "B epic", "-t", "epic", "-d", "x")["id"]
    kids = [
        ws.bd(
            "csaf-toolkit", "create", f"B work {n}", "-t", "task", "-l", "human-task",
            "--parent", eb, "-d", "Spec tasks: 1.1",
        )["id"]
        for n in range(4)
    ]  # fmt: skip
    state = {"specs": {f"csaf-toolkit:{CHANGE}-b": {
        "tickets": {k: ["1.1"] for k in kids}, "epic": eb, "commit": "abc", "tasks": {"1.1": "x"},
    }}}  # fmt: skip
    _save_state(ws, state)
    return eb, kids


def test_req38_d_ticket_of_another_folder_is_a_gap_and_untouched(workspace, tmp_path):
    ws = workspace()
    add_change(ws)
    eb, kids = _record_b(ws)
    b_before = {k: ws.issues("csaf-toolkit")[k] for k in kids}
    state_before = _state(ws)["specs"][f"csaf-toolkit:{CHANGE}-b"]
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    body = """
e = epic()
t = [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.2", "2.1")]
finish(X["kids"] + t, ("1.1", "1.2", "2.1"))
"""
    _attach(ws, tid, _hook(tmp_path, body, {"kids": kids}))
    out = ws.orch("run", "--max", "1")
    assert "tasks of tasks.md: 1.1." in _sent_back(ws, tid)
    assert f"not accepted: recorded for csaf-toolkit:{CHANGE}-b" in out
    assert {k: ws.issues("csaf-toolkit")[k] for k in kids} == b_before
    assert _state(ws)["specs"][f"csaf-toolkit:{CHANGE}-b"] == state_before


def test_req38_d_epic_of_the_plan_is_never_the_foreign_epic(workspace, tmp_path):
    ws = workspace()
    add_change(ws)
    eb, kids = _record_b(ws)
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "--change", "add-json-export").strip()
    body = """
e = epic()
finish(X["kids"] + full(e), ("1.1", "1.2", "2.1"))
"""
    _attach(ws, tid, _hook(tmp_path, body, {"kids": kids}))
    ws.orch("run", "--max", "1")
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    specs_state = _state(ws)["specs"]
    rec = specs_state[KEY]
    assert rec["epic"] != eb and not set(kids) & set(rec["tickets"])
    assert specs_state[f"csaf-toolkit:{CHANGE}-b"]["epic"] == eb
    assert all("change:" not in "".join(ws.issues("csaf-toolkit")[k]["labels"]) for k in kids)


def test_req38_e_short_id_resolving_to_a_longer_id_is_skipped(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()

    def alias(d):
        d["i"]["csaf-toolkit-s"] = {
            "id": "csaf-toolkit-s1x", "title": "Long", "description": "Spec tasks: 1.1",
            "priority": 2, "issue_type": "task", "status": "open", "assignee": "",
            "labels": ["human-task"], "deps": [],
        }  # fmt: skip

    body = """
e = epic()
t = [mk("Implement spec task " + n, "Spec tasks: " + n, parent=e) for n in ("1.2", "2.1")]
finish(["csaf-toolkit-s"] + t, ("1.1", "1.2", "2.1"))
"""
    tid, out = _plan(ws, tmp_path, body, prepare=lambda: _edit_db(ws, alias))
    assert "tasks of tasks.md: 1.1." in _sent_back(ws, tid)
    assert "created id 'csaf-toolkit-s' not accepted: resolves to csaf-toolkit-s1x" in out
    calls = [c["argv"] for c in _bd_calls(log) if "csaf-toolkit-s" in c["argv"]]
    assert calls and all(c[0] == "show" for c in calls)
    assert not any("csaf-toolkit-s1x" in c["argv"] for c in _bd_calls(log))


# ------------------------------------------------------------------ REQ-245 change ticket tree


def _outside_body(marker):
    return f"""
import os
C = tid.split(".")[0]
if not os.path.exists({str(marker)!r}):
    o = bd("create", "Own epic", "-t", "epic", "-d", "x")["id"]
    open({str(marker)!r}, "w").write(o)
    finish([o, *full(o)], ("1.1", "1.2", "2.1"))
else:
    o = open({str(marker)!r}).read()
    for i in sorted((x["id"] for x in bd("list", "--all") or []), reverse=True):
        if i == o or i.startswith(o + "."):
            bd("close", i)
    finish(full(C), ("1.1", "1.2", "2.1"))
"""


def test_req245_planner_creates_its_own_epic(workspace, tmp_path):
    ws = workspace()
    tid, _ = _plan(ws, tmp_path, _outside_body(tmp_path / "marker"))
    findings = _sent_back(ws, tid)
    outside = (tmp_path / "marker").read_text(encoding="utf-8")
    change = tid.split(".")[0]
    assert f"These tickets are not below the change ticket {change}: {outside}" in findings
    assert f"--parent {change}" in findings


def test_req245_outside_tickets_closed_next_attempt(workspace, tmp_path):
    ws = workspace()
    tid, _ = _plan(ws, tmp_path, _outside_body(tmp_path / "marker"))
    _sent_back(ws, tid)
    out = ws.orch("run", "--max", "1")
    assert "Traceback" not in out
    st, _ = plan_state(ws, tid)
    rec = _state(ws)["specs"][KEY]
    assert rec["commit"] and st["attempts"] == 1
    assert rec["epic"] == rec["change_ticket"] == tid.split(".")[0]


def test_req245_c_finding_lists_twenty_ids_and_a_count(workspace, tmp_path):
    ws = workspace()
    body = """
C = tid.split(".")[0]
o = [mk("Own " + str(n), "x") for n in range(25)]
finish(o + full(C), ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    findings = _sent_back(ws, tid)
    change = tid.split(".")[0]
    listed = re.search(rf"not below the change ticket {change}: (.*?)\. Create every", findings)
    assert listed and listed.group(1).endswith(", … and 5 more")
    ids = listed.group(1).removesuffix(", … and 5 more").split(", ")
    tickets = ws.issues("csaf-toolkit")
    outside = [i for i in tickets if i != change and not i.startswith(change + ".")]
    assert len(ids) == 20 and ids == sorted(ids) and set(ids) <= set(outside)
    assert not any(i.startswith(change + ".") or i in (change, tid) for i in ids)


def test_req245_max_attempts_with_outside_tickets_is_needs_human(workspace, tmp_path):
    ws = workspace()
    marker = tmp_path / "marker.json"
    body = f"""
import os
C = tid.split(".")[0]
if not os.path.exists({str(marker)!r}):
    o = bd("create", "Own epic", "-t", "epic", "-d", "x")["id"]
    created = [o, *full(o)]
    json.dump(created, open({str(marker)!r}, "w"))
else:
    created = json.load(open({str(marker)!r}))
finish(created, ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body)
    _sent_back(ws, tid)
    out = ws.orch("run", "--max", "1")
    assert "Traceback" not in out
    change = tid.split(".")[0]
    assert f"plan keeps tickets outside the change ticket {change}" in out
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]
    assert not _state(ws)["specs"][KEY].get("commit")


def test_req245_e_req250_a_record_without_change_ticket(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()

    def earlier_version():
        state = _state(ws)
        state["specs"][KEY].pop("change_ticket")
        _save_state(ws, state)

    body = """
e = bd("create", "Planner epic", "-t", "epic", "-d", "x")["id"]
finish([e, *full(e)], ("1.1", "1.2", "2.1"))
"""
    tid, _ = _plan(ws, tmp_path, body, prepare=earlier_version)
    tickets = ws.issues("csaf-toolkit")
    assert tickets[tid]["status"] == "closed"
    rec = _state(ws)["specs"][KEY]
    epic = next(i for i, x in tickets.items() if x["title"] == "Planner epic")
    assert rec["epic"] == epic and "change_ticket" not in rec and rec["commit"]
    assert [tid, "related"] in tickets[epic].get("links", [])
    assert not [
        c for c in _bd_calls(log) if c["argv"][:1] == ["update"] and "--parent" in c["argv"]
    ]


def test_req244_d_free_text_plan_creates_no_change_ticket(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    tid = ws.orch("plan", "--repo", "csaf-toolkit", "Add an export").strip()
    created = [c["argv"] for c in _bd_calls(log) if c["argv"][:1] == ["create"]]
    assert len(created) == 1 and created[0][1] == "Plan: Add an export"
    assert "--parent" not in created[0] and "epic" not in created[0]
    assert [x["title"] for x in ws.issues("csaf-toolkit").values()] == ["Plan: Add an export"]
    assert tid in ws.issues("csaf-toolkit")
