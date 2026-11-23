"""Single-repo mode: an OpenSpec change from plan to archive without system roles (REQ-63)."""

from __future__ import annotations

import json
import re
import tomllib

import pytest

from tests.e2e.test_openspec import add_change, git

pytestmark = pytest.mark.component("ops")


def test_single_repo_openspec_change_from_plan_to_archive(workspace):
    ws = workspace(single=True)
    add_change(ws, "app")
    plan_id = ws.orch("plan", "--change", "add-json-export").strip()

    log = ""
    for _ in range(10):
        log += ws.orch("run", "--once")
        ws.approve_all()
        if not ws.open_ids("app"):
            break
    assert ws.open_ids("app") == []

    # orch pops a review's state entry once the review ends, so the work -> review mapping is
    # read from its "done, review <id>" log line and the state is checked for leftovers.
    mapped = dict(re.findall(r"(\S+): done, review (\S+) \(", log))
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    assert state["reviews"] == {}

    issues = ws.issues("app")
    roles = tomllib.loads((ws.sys / "orch.toml").read_text(encoding="utf-8"))["roles"]

    plan_labels = issues[plan_id]["labels"]
    assert "role:plan" in plan_labels and "role:system-plan" not in plan_labels

    work = [x for x in issues.values() if x["title"].startswith("Implement spec task")]
    assert len(work) == 3 and all(x["status"] == "closed" for x in work)
    merged = git(ws, "app", "log", "develop", "--merges", "--format=%s")
    for x in work:
        assert x["id"] in merged, f"{x['id']} not merged into develop"

    archive = [x for x in issues.values() if x["title"].startswith("Archive")]
    assert len(archive) == 1
    assert "role:spec-archive" in archive[0]["labels"] and archive[0]["status"] == "closed"

    assert "JSON export" in git(ws, "app", "show", "develop:openspec/specs/export/spec.md")

    # REQ-63 (a): no role label outside the configured roles
    for x in issues.values():
        for label in x["labels"]:
            if label.startswith("role:"):
                assert label[5:] in roles, f"{x['id']} has unknown {label}"

    # REQ-63 (b): every merged work ticket whose role has a review_role has a closed review
    for x in work:
        role = next(lb[5:] for lb in x["labels"] if lb.startswith("role:"))
        if not roles[role].get("review_role"):
            continue
        r = mapped.get(x["id"])
        assert r, f"no review mapped to {x['id']}"
        assert issues[r]["status"] == "closed" and "review" in issues[r]["labels"]
