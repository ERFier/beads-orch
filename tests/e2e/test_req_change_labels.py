"""REQ-39 (change label value) and REQ-40 (labels and epic links, never fatal), offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import beads_orch
from beads_orch.adapters import specs as adapters_specs
from tests.e2e.test_openspec import TASKS, add_change, archives, change_tickets, git

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"
NAME = "add-json-export"
LABEL = f"change:{NAME}"
PROMPTS = Path(beads_orch.__file__).parent / "prompts"


def _calls(log):
    return [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]


def _commit_folder(ws, name):
    """A bare OpenSpec-style folder `openspec/changes/<name>` with a tasks.md."""
    c = ws.root / DB / "openspec/changes" / name
    (c / "specs").mkdir(parents=True)
    (c / "proposal.md").write_text("# Proposal\n\n## Why\nOdd name.\n")
    (c / "tasks.md").write_text(TASKS)
    git(ws, DB, "add", ".")
    git(ws, DB, "commit", "-qm", f"Propose {name}")


# ------------------------------------------------------------------ REQ-39


@pytest.mark.parametrize(
    ("path", "label"),
    [
        ("openspec/changes/plan-integrity", "change:plan-integrity"),
        ("specs/003-account-deletion", "change:003-account-deletion"),
    ],
)
def test_req39_a_label_values(path, label):
    assert adapters_specs.change_label(adapters_specs.Ref("r", path)) == label


@pytest.mark.parametrize("name", ["a b", "a,b", "a\tb", "a\x1bb"])
def test_req39_b_unsafe_names_give_no_label(name):
    assert adapters_specs.change_label(adapters_specs.Ref("r", f"openspec/changes/{name}")) is None


def test_req39_c_folder_with_a_comma_is_planned_without_a_label(workspace, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    ws = workspace()
    add_change(ws)
    _commit_folder(ws, "a,b")
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tid = ws.orch("plan", "--repo", DB, "--change", "a,b").strip()
    out = ws.orch("run", "--max", "1")
    assert "no change label for folder name 'a,b'" in out, out
    assert ws.issues(DB)[tid]["status"] == "closed"
    for i in ws.issues(DB).values():
        assert not [lb for lb in i["labels"] if lb.startswith("change:")], i
    calls = _calls(log)
    assert not [c for c in calls if c[:2] == ["label", "add"] and "change:" in " ".join(c)]
    for _ in range(8):  # build, merge and archive the folder
        ws.orch("run", "--once")
        ws.approve_all()
        if archives(ws):
            break
    assert archives(ws), "archive ticket not created"
    creates = [
        c for c in _calls(log) if c[0] == "create" and c[1].startswith("Archive OpenSpec change")
    ]
    assert len(creates) == 1
    c = creates[0]
    lists = [c[i + 1] for i, a in enumerate(c) if a == "-l"]
    assert len(lists) == 1
    assert sorted(lists[0].split(",")) == ["branch:docs", "role:spec-archive"]
    assert not any("change:" in a for a in c)


# ------------------------------------------------------------------ REQ-40


def _plan_and_run(ws):
    tid = ws.orch("plan", "--repo", DB, "--change", NAME).strip()
    out = ws.orch("run", "--max", "1")
    return tid, out


def test_req40_a_plan_labels_exactly_its_tickets_and_links_the_epic(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_PLAN_LIST_EPIC", "1")
    ws = workspace()
    add_change(ws)
    tid, _ = _plan_and_run(ws)
    issues = ws.issues(DB)
    epics = [i for i, x in issues.items() if x["issue_type"] == "epic"]
    assert len(epics) == 1
    created = {x["id"] for x in change_tickets(ws).values()}
    assert len(created) == 3
    labelled = {x["id"] for x in ws.bd(DB, "list", "--all", "--label", LABEL)}
    assert labelled == {tid, epics[0], *created}
    assert [tid, "related"] in issues[epics[0]].get("links", [])


def test_req40_b_replan_labels_only_descendants_and_logs_the_sibling(
    workspace, tmp_path, monkeypatch
):
    monkeypatch.setenv("FAKE_BD_FAIL", "never-matches")
    ws = workspace()
    root = ws.bd(DB, "create", "Root", "-t", "epic")["id"]
    sibling = ws.bd(DB, "create", "Sibling S", "-t", "task", "--parent", root)["id"]
    hook = tmp_path / "hook.py"
    hook.write_text(
        "import json, subprocess\n"
        "if 'failed repeatedly' in p.splitlines()[0]:\n"
        "    def mk(n):\n"
        "        r = subprocess.run(['bd', 'create', n, '-t', 'task', '-l', 'role:impl-simple',\n"
        "                            '--parent', tid, '--metadata', '{\"test\": \"true\"}', '--json'],\n"
        "                           capture_output=True, text=True)\n"
        "        return json.loads(r.stdout)['id']\n"
        f"    kids = [mk('Sub 1'), mk('Sub 2'), {sibling!r}]\n"
        "    subprocess.run(orch + ['result'], text=True, check=True,\n"
        "                   input=json.dumps({'status': 'done', 'created': kids}))\n"
        "    EXIT = 0\n"
    )
    tid = ws.bd(
        DB,
        "create",
        "Add broken thing",
        "-t",
        "task",
        "--parent",
        root,
        "-l",
        f"role:impl-simple,{LABEL}",
        "--metadata",
        '{"test": "false"}',
        "-d",
        f"FAKE_HOOK: {hook}",
    )["id"]
    out = ws.orch("run", "--max", "5")
    assert "escalated impl-complex → replan" in out, out
    issues = ws.issues(DB)
    for k in (f"{tid}.1", f"{tid}.2"):
        assert LABEL in issues[k]["labels"], (k, issues[k])
    assert LABEL not in issues[sibling]["labels"]
    assert f"{tid}: replan created id {sibling!r} not labelled: not a descendant" in out, out


def test_req40_c_archive_ticket_carries_the_label(workspace):
    ws = workspace()
    add_change(ws)
    ws.orch("plan", "--repo", DB, "--change", NAME)
    for _ in range(12):
        ws.orch("run", "--once")
        ws.approve_all()
        if archives(ws):
            break
    assert len(archives(ws)) == 1
    assert LABEL in archives(ws)[0]["labels"]
    assert archives(ws)[0]["id"] in {x["id"] for x in ws.bd(DB, "list", "--all", "--label", LABEL)}


def test_req40_d_failing_label_add_is_logged_and_the_loop_continues(workspace, monkeypatch):
    ws = workspace()
    add_change(ws)
    tid = ws.orch("plan", "--repo", DB, "--change", NAME).strip()
    monkeypatch.setenv("FAKE_BD_FAIL", f"label add {tid} {LABEL}")
    out = ws.orch("run", "--max", "2")
    assert f"{tid}: could not add label {LABEL}" in out, out
    assert "Traceback" not in out
    assert ws.issues(DB)[tid]["status"] == "closed"
    assert LABEL not in ws.issues(DB)[tid]["labels"]
    # the loop went on: the ticket the plan created was dispatched
    started = [x for x in change_tickets(ws).values() if x["status"] != "open" or x["assignee"]]
    assert started, out


def test_req40_d_failing_dep_add_is_logged_and_the_plan_still_closes(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_PLAN_LIST_EPIC", "1")
    ws = workspace()
    add_change(ws)
    tid = ws.orch("plan", "--repo", DB, "--change", NAME).strip()
    monkeypatch.setenv("FAKE_BD_FAIL", "dep add")
    out = ws.orch("run", "--max", "2")
    assert f": could not add related link to {tid}" in out, out
    assert "Traceback" not in out
    assert ws.issues(DB)[tid]["status"] == "closed"
    assert LABEL in ws.issues(DB)[tid]["labels"]


def test_req40_e_bundled_prompts_never_add_change_labels():
    files = sorted(PROMPTS.rglob("*.md"))
    assert files
    for f in files:
        assert "bd label add change:" not in f.read_text(encoding="utf-8"), f
