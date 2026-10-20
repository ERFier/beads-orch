from __future__ import annotations

import pytest

from beads_orch import pipeline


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
