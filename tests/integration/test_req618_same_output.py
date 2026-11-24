"""REQ-618 "Same output": `orch status`, `orch pending` and `orch queue --all --json` print on
a fixed fixture exactly what they printed before the view computations moved to `app.readmodel`.

The expected texts below are literals captured from the code before that move. The fixture is
built only from fakes and inputs (fake bd, state file, config); no `cli` name is patched.
"""

from __future__ import annotations

import json
import re

import pytest

pytestmark = pytest.mark.component("dispatch")

REPO = "csaf-toolkit"
BASE, EPIC, MEMBER = "csaf-toolkit-001", "csaf-toolkit-002", "csaf-toolkit-002.1"
IN_REVIEW, REVIEW = "csaf-toolkit-003", "csaf-toolkit-004"
QUESTIONED, QUESTION = "csaf-toolkit-005", "csaf-toolkit-006"
NEW, BLOCKED = "csaf-toolkit-007", "csaf-toolkit-008"

# The only values that vary per run: the temp path in the schedule line and the host name line.
# Both lines are replaced whole by a fixed token; nothing else is masked.
_VARYING = (
    (re.compile(r"^Schedule: none \(.* not found\)$", re.M), "Schedule: none (<PATH> not found)"),
    (re.compile(r"^host .* \(from hostname\)$", re.M), "host <HOST> (from hostname)"),
)


def normalise(text: str) -> str:
    for pattern, token in _VARYING:
        text = pattern.sub(token, text)
    return text


STATUS = """\
== sys: 0 open, 0 ready to merge (0 need your approval), 0 need you, 0 human tasks, 0 backlog
== csaf-toolkit: 9 open, 1 ready to merge (1 need your approval), 0 need you, 0 human tasks, 0 backlog
   In review:
     csaf-toolkit-003 → review csaf-toolkit-004
   Ready to merge: csaf-toolkit-001
     csaf-toolkit-001: needs your approval → orch approve csaf-toolkit-001
     csaf-toolkit-001: approved by alice at 2026-11-01T10:00:00Z (tip aaaaaaaaaaaa), merges at the next pass of orch run
   Waiting for an answer:
     csaf-toolkit-005: csaf-toolkit-006 (human) Which?
== csaf-pipeline: 0 open, 0 ready to merge (0 need your approval), 0 need you, 0 human tasks, 0 backlog
Pipeline: review 1 (oldest ?), rework 0, in flight 0, new 2 (oldest ?)
in review 1, queued for merge 1, new running 0, limit 1: new work held
Open questions for you: 1
Tools:
  fake  generic  fake  -  -
  qwen  generic  qwen  -  -
Schedule: none (<PATH> not found)
host <HOST> (from hostname)
Jobs: none
Changes:
  integration/foo  change foo (epic csaf-toolkit-002): 1 open ticket; held — base conflict in a.py; resolving in csaf-toolkit-002.1
"""

PENDING = """\
csaf-toolkit-001 (csaf-toolkit): Base ready
   needs your approval → orch approve csaf-toolkit-001
   tip unreadable
   approved by alice at 2026-11-01T10:00:00Z (tip aaaaaaaaaaaa), merges at the next pass of orch run
"""

WIP = "1 in review, 1 queued for merge, 0 new running, wip_limit 1"

QUEUE = {
    "v": 1,
    "held": None,
    "repos": [
        {"repo": "sys", "next": [], "waiting": []},
        {
            "repo": "csaf-toolkit",
            "next": [
                {
                    "id": REVIEW,
                    "role": "review",
                    "tool": "fake",
                    "stage": "review",
                    "expedited": False,
                    "position": 5,
                }
            ],
            "waiting": [
                {"id": MEMBER, "role": "impl-simple", "reason": "wip", "detail": WIP},
                {
                    "id": QUESTIONED,
                    "role": "impl-simple",
                    "reason": "question",
                    "detail": f"{QUESTION} (human)",
                },
                {"id": NEW, "role": "impl-complex", "reason": "wip", "detail": WIP},
                {"id": BLOCKED, "role": "impl-simple", "reason": "blocked", "detail": QUESTIONED},
            ],
        },
        {"repo": "csaf-pipeline", "next": [], "waiting": []},
    ],
}


@pytest.fixture
def fixture_ws(workspace):
    """Ready-to-merge ticket with a stored approval, a change member under an integration record
    with a conflict, a ticket in review, a question-blocked ticket, WIP-held and blocked tickets."""
    ws = workspace()
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text().replace("max_attempts = 2\n", "max_attempts = 2\nwip_limit = 1\n"),
        encoding="utf-8",
    )

    def mk(title, labels="", *extra):
        return ws.bd(REPO, "create", title, "-t", "task", "-l", labels, *extra)["id"]

    assert mk("Base ready", "ready-to-merge") == BASE
    assert mk("Change epic") == EPIC
    assert mk("Change member", "role:impl-simple", "--parent", EPIC) == MEMBER
    assert mk("In review", "awaiting-review") == IN_REVIEW
    assert mk("Review it", "role:review") == REVIEW
    assert mk("Question blocked", "role:impl-simple") == QUESTIONED
    assert mk("Question") == QUESTION
    assert mk("New work", "role:impl-complex") == NEW
    assert mk("Blocked one", "role:impl-simple") == BLOCKED
    ws.bd(REPO, "dep", "add", BLOCKED, QUESTIONED)
    ws.bd(REPO, "update", QUESTIONED, "--status", "blocked")
    orchestra = ws.sys / ".orchestra"
    orchestra.mkdir(exist_ok=True)
    state = {
        "approvals": {
            f"{REPO}:{BASE}": {"by": "alice", "at": "2026-11-01T10:00:00Z", "tip": "a" * 40}
        },
        "reviews": {f"{REPO}:{REVIEW}": IN_REVIEW},
        "specs": {
            f"{REPO}:openspec/changes/foo": {
                "epic": EPIC,
                "integration_branch": "integration/foo",
                "conflict": ["a.py"],
                "conflict_ticket": MEMBER,
            }
        },
    }
    (orchestra / "state.json").write_text(json.dumps(state), encoding="utf-8")
    qdir = orchestra / "questions"
    qdir.mkdir()
    q = {
        "id": QUESTION,
        "db": REPO,
        "blocks": QUESTIONED,
        "answerer": "human",
        "question": "Which?",
    }
    (qdir / f"{REPO}__{QUESTION}.json").write_text(json.dumps(q), encoding="utf-8")
    return ws


def test_req618_same_output_status(fixture_ws):
    assert normalise(fixture_ws.orch("status")) == STATUS


def test_req618_same_output_pending(fixture_ws):
    assert fixture_ws.orch("pending") == PENDING


def test_req618_same_output_queue_json(fixture_ws):
    assert json.loads(fixture_ws.orch("queue", "--all", "--json")) == QUEUE
