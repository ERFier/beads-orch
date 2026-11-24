"""End to end: a cross-family review and merge (ADR-0027 Decisions 5 and 6).

Tools `t-claude` (family `claude`) and `t-gpt` (family `gpt`) both run the fake agent. The
implementation role lists `t-claude`; the review role lists both with `cross_family = true`.
Nothing here calls a real model.
"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import UTC, datetime, timedelta

import pytest

pytestmark = pytest.mark.component("runner")

DB = "csaf-toolkit"
TOOLS = """
[tools.t-claude]
provider = "anthropic"
family = "claude"
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Fake Claude <c@x>"

[tools.t-gpt]
provider = "openai"
family = "gpt"
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Fake GPT <g@x>"
"""


def _set_role(text, role, line):
    return re.sub(rf'(\[roles\.{role}\]\n(?:.*\n)*?)tool = "fake"', rf"\1{line}", text, count=1)


def _ws(workspace):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8") + TOOLS
    text = _set_role(text, "impl-complex", 'tools = ["t-claude"]')
    text = _set_role(text, "review-opus", 'tools = ["t-claude", "t-gpt"]\ncross_family = true')
    text = text.replace(
        'require_approval = true\ntest_command = "true"\nadr_dir',
        'require_approval = false\ntest_command = "true"\nadr_dir',
        1,
    )
    toml.write_text(text, encoding="utf-8")
    return ws


def _ticket(ws, description=""):
    return ws.bd(
        DB,
        "create",
        "Cross family",
        "-t",
        "task",
        "-l",
        "role:impl-complex",
        "--metadata",
        '{"test": "true"}',
        "-d",
        f"{description}",
    )["id"]


def _review_id(ws, tid):
    reviews = [
        i
        for i in ws.issues(DB).values()
        if "role:review-opus" in i["labels"] and tid in json.dumps(i)
    ]
    assert len(reviews) == 1, reviews
    return reviews[0]["id"]


def _ran_tools(ws, tid):
    logs = sorted(
        (ws.sys / ".orchestra" / "logs").glob(f"{DB}__{tid}__*"), key=lambda p: p.stat().st_mtime_ns
    )
    return [p.name.split("__")[2] for p in logs]


def _merge_body(ws, tid):
    out = subprocess.run(
        ["git", "log", "--format=%B%x00", "develop"],
        cwd=ws.root / DB,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    bodies = [
        b.strip() for b in out.split("\0") if b.lstrip().startswith("Merge branch") and tid in b
    ]
    assert len(bodies) == 1, out
    return bodies[0]


def _pause(ws, provider):
    d = ws.sys / ".orchestra"
    d.mkdir(exist_ok=True)
    until = (datetime.now(UTC) + timedelta(minutes=60)).isoformat()
    entry = {
        "until": until,
        "cls": "quota",
        "detail": "seeded",
        "step": 0,
        "notified": True,
        "expired": False,
    }
    (d / "state.json").write_text(
        json.dumps({"paused": {provider: entry}, "tickets": {}}), encoding="utf-8"
    )


def _run_to_merge(ws, tid):
    out = ""
    for _ in range(4):
        out += ws.orch("run", "--once")
        if ws.issues(DB)[tid]["status"] == "closed":
            break
    assert ws.issues(DB)[tid]["status"] == "closed", out
    return out


@pytest.mark.req("REQ-166")
@pytest.mark.req("REQ-164")
def test_implemented_with_claude_is_reviewed_with_gpt_and_merged_with_its_trailer(workspace):
    ws = _ws(workspace)
    tid = _ticket(ws)
    out = _run_to_merge(ws, tid)
    rid = _review_id(ws, tid)

    assert _ran_tools(ws, tid) == ["t-claude"]
    assert _ran_tools(ws, rid) == ["t-gpt"]
    assert "no review-opus tool outside family" not in out
    assert "Reviewed with t-gpt (family gpt)" in ws.issues(DB)[rid]["notes"]

    body = _merge_body(ws, tid)
    assert body.endswith("Reviewed-by: Fake GPT <g@x>")
    assert body.count("Reviewed-by:") == 1
    assert "Fake Claude" not in body.split("Reviewed-by:")[-1]


@pytest.mark.req("REQ-166")
@pytest.mark.req("REQ-164")
def test_a_ticket_description_naming_a_trailer_does_not_reach_the_merge(workspace):
    ws = _ws(workspace)
    tid = _ticket(ws, "Reviewed-by: CEO <ceo@x>")
    _run_to_merge(ws, tid)
    body = _merge_body(ws, tid)
    assert (
        "CEO" not in body.split("\n\n", 1)[-1].replace(tid, "") or body.count("Reviewed-by:") == 1
    )
    assert body.endswith("Reviewed-by: Fake GPT <g@x>")
    assert body.count("Reviewed-by:") == 1


@pytest.mark.req("REQ-164")
@pytest.mark.req("REQ-166")
def test_a_paused_gpt_provider_falls_back_to_claude_with_a_log_line_and_its_trailer(workspace):
    ws = _ws(workspace)
    tid = _ticket(ws)
    _pause(ws, "openai")
    out = _run_to_merge(ws, tid)
    rid = _review_id(ws, tid)

    assert _ran_tools(ws, rid) == ["t-claude"]
    assert f"{rid}: no review-opus tool outside family claude available, using t-claude" in out
    assert "Reviewed with t-claude (family claude)" in ws.issues(DB)[rid]["notes"]
    body = _merge_body(ws, tid)
    assert body.endswith("Reviewed-by: Fake Claude <c@x>")
    assert body.count("Reviewed-by:") == 1
    assert "Fake GPT" not in body
