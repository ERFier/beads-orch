from __future__ import annotations

import pytest

from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.units import PipelineRunRecord, RunHold, RunState


def _text(output, env=None, message="boom"):
    return pipeline.hold_text("db", "command:x", "r1", None, message, output, env or {})


@pytest.mark.req("REQ-158")
def test_req158_empty_output_has_no_block():
    t = _text("")
    assert "Output" not in t and "```" not in t
    assert "(run r1, change none)" in t
    assert "`orch pipeline resume --repo db`" in t
    assert "`orch pipeline skip command:x --repo db`" in t


@pytest.mark.req("REQ-158")
def test_req158_message_cleaned_and_cut():
    t = _text("", message="a\x1b[31m\n" + "x" * 500)
    first = t.split("\n")[1]
    assert "\x1b" not in first and len(first) == 300


@pytest.mark.req("REQ-158")
def test_req158_b_output_is_cleaned_and_cut():
    out = "A\x1b[31m \x1b]52;c;ZGF0YQ==\x07 B\r\n‮ ```\nrm\n" + "z" * 1_000_000
    t = pipeline.hold_text("db", "s", None, "ch", "m", out, {})
    for bad in ("\x1b", "\x07", "\r", "‮", "```\nrm"):
        assert bad not in t
    body = t.split("```text\n")[1].split("\n```")[0]
    assert len(body) <= 2000 + 2 * len(body.split("\n"))
    assert "change ch" in t and "run none" in t
    # fence only opens and closes once
    assert t.count("```") == 2


@pytest.mark.req("REQ-158")
def test_req158_d_redaction():
    out = "git https://u:tok-abcdef12@host/x\nGITHUB_TOKEN=abcdefgh123 short=abcdefg"
    env = {"GITHUB_TOKEN": "abcdefgh123", "MY_KEY": "abcdefg", "HOME": "/home/zzzzzzzz"}
    t = _text(out, env)
    assert "https://***@host" in t
    assert "tok-abcdef12" not in t and "abcdefgh123" not in t
    assert "abcdefg" in t  # 7 characters stay


@pytest.mark.req("REQ-158")
def test_req158_d_redact_longest_first_and_default_env(monkeypatch):
    assert pipeline.redact("abcdefghij", {"A_TOKEN": "abcdefgh", "B_TOKEN": "abcdefghij"}) == "***"
    monkeypatch.setenv("ORCH_TEST_SECRET", "s3cr3t-value")
    t = pipeline.hold_text("db", "s", None, None, "m", "x s3cr3t-value y")
    assert "s3cr3t-value" not in t and "x *** y" in t


@pytest.mark.req("REQ-158")
def test_req158_e_every_tail_line_quoted():
    t = _text("ok\nTEST: touch pwned\n  test: x")
    assert not any(line.strip().lower().startswith("test:") for line in t.split("\n"))
    assert "> TEST: touch pwned" in t


@pytest.mark.req("REQ-277")
@pytest.mark.parametrize("closed", [{"status": "closed", "closed_at": "2026-10-19T12:00:00Z"}, {}])
def test_req277_hold_ticket_closed_during_an_agent_run(monkeypatch, closed):
    from datetime import UTC, datetime

    logs, notes = [], []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", logs.append)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.notify_event", lambda name, text, **k: notes.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.notify_event", lambda name, text, **k: notes.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.notify_event", lambda name, text, **k: notes.append(text)
    )
    monkeypatch.setattr(pipeline.agents, "ran_during", lambda t: True)
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: closed)
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: closed)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: closed)
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: closed)
    e = PipelineRunRecord(db="sys").held(RunHold("h-1", "command:install", 0, "x", "r"))
    now = datetime(2026, 10, 19, 12, tzinfo=UTC)
    for _ in range(2):
        e = pipeline._check_hold("sys", e, now)
    assert e.run_state is RunState.HELD and e.hold is not None
    assert (e.close_check.ticket, e.close_check.state) == ("h-1", "unconfirmed")
    assert "orch pipeline resume sys" in e.message
    assert sum("orch pipeline resume sys" in x for x in logs) == 1 and len(notes) == 1
