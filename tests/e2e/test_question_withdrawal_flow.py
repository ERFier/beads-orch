"""A question whose ticket closes without an answer is withdrawn (beads-orch-jekid)."""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.component("tracker")


def test_question_closed_without_answer_is_withdrawn_and_asker_not_restarted(workspace):
    """An unanswered question keeps its asker idle; once its ticket closes it is withdrawn once."""
    ws = workspace()
    db = "csaf-toolkit"
    asker = ws.bd(
        db, "create", "Add widget", "-t", "task", "-l", "role:impl-simple",
        "--metadata", '{"test": "true"}', "-p", "1",
    )["id"]  # fmt: skip
    qt = ws.bd(db, "create", "Which widget?", "-t", "task", "-d", "x")["id"]
    qdir = ws.sys / ".orchestra" / "questions"
    qdir.mkdir(parents=True, exist_ok=True)
    rec = {"id": qt, "db": db, "blocks": asker, "question": "Which widget?", "answer": None}
    path = qdir / f"{db}__{qt}.json"
    path.write_text(json.dumps(rec), encoding="utf-8")
    starting = f"{asker} ({db}): starting"
    out = "".join(ws.orch("run", "--once") for _ in range(3))
    assert starting not in out  # the question is unanswered: no paid run to learn it
    assert json.loads(path.read_text(encoding="utf-8"))["answer"] is None
    ws.bd(db, "close", qt)  # closed by anything but an answer
    out = "".join(ws.orch("run", "--once") for _ in range(3))
    got = json.loads(path.read_text(encoding="utf-8"))
    assert got["answered_by"] == "orch" and got["answer"].startswith("withdrawn:")
    assert out.count(f"{qt} withdrawn") == 1
    assert out.count(starting) == 1  # the asker resumes after the withdrawal
    assert "waiting for an answer" not in out
