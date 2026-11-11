from __future__ import annotations

import dataclasses
import zoneinfo
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.adapters.strategies import ClaudeCode, Codex, Generic, Strategy, parse_reset
from beads_orch.core.failures import Failure
from beads_orch.platform import hooks
from tests.linearity import assert_linear, assert_not_slower


def test_generic_registered():
    assert isinstance(hooks.STRATEGIES["generic"], Generic)


def test_generic_command():
    g = Generic()
    cmd = ["agent", "-p", "{prompt}", "--x", "--p={prompt}"]
    want = ["agent", "-p", "hi", "--x", "--p=hi"]
    assert g.command(cmd, "hi", "S", False) == want
    assert g.command(cmd, "hi", "S", True) == want


def test_generic_env_and_classify():
    assert Generic().env() == {}
    msg = "You've hit your session limit · resets 4:20pm (Europe/Berlin)"
    assert Generic().classify(msg, "") is None


def test_registration_replaces(monkeypatch):
    monkeypatch.setattr(hooks, "STRATEGIES", dict(hooks.STRATEGIES))

    class Other(Strategy):
        pass

    assert hooks.strategy("generic")(Other) is Other
    assert isinstance(hooks.STRATEGIES["generic"], Other)


def test_failure_frozen():
    f = Failure("quota", "x")
    assert f.until is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        f.cls = "y"


def _cfg(tmp_path, tool_body):
    from beads_orch.platform.config import Config

    p = tmp_path / "orch.toml"
    p.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n[roles]\n'
        f"[tools.t]\n{tool_body}\n",
        encoding="utf-8",
    )
    return Config().load(p)


def test_provider_of(tmp_path, monkeypatch):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    class Anth(Strategy):
        name = "claude-code"
        default_provider = "anthropic"

    monkeypatch.setitem(hooks.STRATEGIES, "claude-code", Anth())
    cfg = _cfg(tmp_path, 'cmd = ["agent"]')
    cfg.tools["claude"] = {"cmd": ["claude", "-p"]}
    cfg.tools["qwen"] = {"cmd": ["agent"]}
    cfg.tools["x"] = {"cmd": ["agent"], "provider": "x"}
    monkeypatch.setattr(config, "C", cfg)
    assert strategies.provider_of("claude") == "anthropic"
    assert strategies.provider_of("qwen") == "qwen"
    assert strategies.provider_of("x") == "x"


def test_family_of_and_tool_model(tmp_path, monkeypatch):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    class Anth(Strategy):
        name = "claude-code"
        default_family = "claude"

    monkeypatch.setitem(hooks.STRATEGIES, "claude-code", Anth())
    cfg = _cfg(tmp_path, 'cmd = ["agent"]')
    cfg.tools["claude"] = {"cmd": ["claude", "-p"]}
    cfg.tools["opencode"] = {"cmd": ["opencode"]}
    cfg.tools["q"] = {"cmd": ["agent"], "family": "qwen", "model": "qwen3"}
    monkeypatch.setattr(config, "C", cfg)
    assert strategies.family_of("claude") == "claude"
    assert strategies.family_of("opencode") is None
    assert strategies.family_of("q") == "qwen"
    assert config.tool_model("opencode") is None
    assert config.tool_model("q") == "qwen3"
    assert config.tool_family("claude") is None


CODEX_CMD = ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]


def test_codex_registered_and_inert():
    c = hooks.STRATEGIES["codex"]
    assert c.sessions is False
    assert c.env() == {}
    want = ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "P"]
    assert c.command(CODEX_CMD, "P", "U", True) == want
    assert c.command(CODEX_CMD, "P", "U", False) == want


@pytest.mark.parametrize(
    "out",
    [
        "session id: 0f8c1a2b-0000-0000-0000-000000000000",
        "Claude AI usage limit reached|1700000000",
        "You've hit your limit · resets 3pm (UTC)",
        "ERROR: You've hit your usage limit",
    ],
)
def test_codex_classify_is_none(out):
    assert hooks.STRATEGIES["codex"].classify(out, "") is None


CODEX_CREDITS = (
    "ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to "
    "continue."
)


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
@pytest.mark.parametrize("ending", ["", "\r"])
def test_codex_classify_out_of_credits_is_quota(stream, ending):
    """ADR-0100: the sole line of stdout or of stderr, equal to the codex literal, is quota."""
    text = CODEX_CREDITS + ending + "\n"
    got = hooks.STRATEGIES["codex"].classify(*((text, "") if stream == "stdout" else ("", text)))
    assert got == Failure("quota", CODEX_CREDITS)


@pytest.mark.parametrize("repeat", [1, 2])
def test_codex_classify_out_of_credits_after_hook_lines_is_quota(repeat):
    """Hook-trace lines around the literal, once or twice, do not hide the quota stop."""
    hook = "hook: SessionStart\nhook: SessionStart Completed\nhook: UserPromptSubmit\n"
    text = hook + (CODEX_CREDITS + "\n") * repeat + "hook: Stop Completed\n"
    c = hooks.STRATEGIES["codex"]
    assert c.classify("", text) == Failure("quota", CODEX_CREDITS)
    assert c.classify(text, "") == Failure("quota", CODEX_CREDITS)


_CODEX_STDERR_BANNER = (
    "OpenAI Codex v0.0.0 (research preview)\n"
    "workdir: /work/tree\n"
    "model: gpt-5\n"
    "--------\n"
    "user\n"
    "You are the implementer for ticket beads-orch-x1.\n"
    "hook: SessionStart\n"
    "hook: SessionStart Completed\n"
    "hook: UserPromptSubmit\n"
    "hook: UserPromptSubmit Completed\n"
)


@pytest.mark.parametrize(
    "text",
    [
        # codex writes its banner, prompt echo and hook traces to stderr, then the literal twice
        _CODEX_STDERR_BANNER + CODEX_CREDITS + "\n" + CODEX_CREDITS + "\n",
        # exec output (a git diff) precedes the literal twice, then the footer
        "exec\ngit diff\n+ x = 1\n- y = 2\n"
        + CODEX_CREDITS
        + "\n"
        + CODEX_CREDITS
        + "\n\ntokens used\n55,319\n",
        "build started\n" + CODEX_CREDITS,
        CODEX_CREDITS + "\n\ntokens used\n55,319\nhook: Stop Completed\n",
    ],
)
def test_codex_classify_last_line_rule_is_quota(text):
    """ADR-0100: the last meaningful line of a stream is the literal (footer and hooks skipped)."""
    c = hooks.STRATEGIES["codex"]
    assert c.classify("", text) == Failure("quota", CODEX_CREDITS)
    assert c.classify(text, "") == Failure("quota", CODEX_CREDITS)


@pytest.mark.parametrize(
    "text",
    [
        "hook: SessionStart\n" + CODEX_CREDITS + "\nthanks",
        "hook: x y\n" + CODEX_CREDITS + "\nbuild started",
        CODEX_CREDITS + "\nthanks",
        CODEX_CREDITS + "\n\ntokens used\nabc",
        CODEX_CREDITS + "\ntokens used\n1,2a",
        CODEX_CREDITS + "\n55,319",
        CODEX_CREDITS + "\ntokens used\n\n\nthanks\n55,319",
        CODEX_CREDITS + "\nERROR: You've hit your usage limit",
        "ERROR: You've hit your usage limit\n"
        + CODEX_CREDITS
        + "\nERROR: You've hit your usage limit",
        "note: " + CODEX_CREDITS,
        CODEX_CREDITS + " (retry later)",
        CODEX_CREDITS.lower(),
        CODEX_CREDITS.replace("Ask", "ask"),
        "You've hit your session limit \u00b7 resets 4:20pm (Europe/Berlin)",
    ],
)
def test_codex_classify_other_codex_output_is_none(text):
    """ADR-0100: a non-literal last line, trailing text, another case, a Claude literal → None.

    Also: a footer whose count is not numeric, a count line without `tokens used`, and a usage
    limit line after the literal.
    """
    c = hooks.STRATEGIES["codex"]
    assert c.classify(text, "") is None
    assert c.classify("", text) is None


def test_codex_provider_and_family(tmp_path, monkeypatch):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    cfg = _cfg(tmp_path, 'cmd = ["agent"]')
    cfg.tools["cx"] = {"cmd": ["codex", "exec", "{prompt}"]}
    cfg.tools["cy"] = {"cmd": ["codex"], "provider": "x"}
    monkeypatch.setattr(config, "C", cfg)
    assert strategies.provider_of("cx") == "openai"
    assert strategies.provider_of("cy") == "x"
    assert strategies.family_of("cx") == "gpt"


def test_validate_strategies(tmp_path):
    from beads_orch.adapters.strategies import validate_strategies
    from beads_orch.platform.config import ConfigError

    validate_strategies(_cfg(tmp_path, 'cmd = ["agent"]\nagent = "generic"'))
    with pytest.raises(ConfigError, match=r"\[tools\.t\] agent names an unknown strategy 'cursor'"):
        validate_strategies(_cfg(tmp_path, 'cmd = ["agent"]\nagent = "cursor"'))


def _utc(*a):
    return datetime(*a, tzinfo=UTC)


BERLIN = zoneinfo.ZoneInfo("Europe/Berlin")


@pytest.mark.parametrize(
    ("when", "now", "want"),
    [
        (
            "4:20pm (Europe/Berlin)",
            datetime(2026, 10, 12, 15, 0, tzinfo=BERLIN),
            _utc(2026, 10, 12, 14, 20),
        ),
        (
            "4:20pm (Europe/Berlin)",
            datetime(2026, 10, 12, 17, 0, tzinfo=BERLIN),
            _utc(2026, 10, 13, 14, 20),
        ),
        ("Oct 11, 12pm (Europe/Berlin)", _utc(2026, 10, 9, 12), _utc(2026, 10, 11, 10)),
        ("12am (UTC)", _utc(2026, 10, 12, 12), _utc(2026, 10, 13, 0)),
        ("12pm (UTC)", _utc(2026, 10, 12, 8), _utc(2026, 10, 12, 12)),
        ("Jan 2, 1pm (UTC)", _utc(2026, 12, 30), _utc(2027, 1, 2, 13)),
        (
            "Oct 11, 12pm (Europe/Berlin)",
            datetime(2026, 10, 11, 14, 0, tzinfo=BERLIN),
            None,
        ),
        ("Nov 11, 1pm (UTC)", _utc(2026, 10, 12), _utc(2026, 10, 12) + timedelta(days=8)),
        ("Feb 29, 1pm (UTC)", _utc(2026, 10, 12), None),
        ("13:99pm (UTC)", _utc(2026, 10, 12), None),
        ("4:20 pm (UTC)", _utc(2026, 10, 12), None),
        ("4:20pm", _utc(2026, 10, 12), None),
        ("", _utc(2026, 10, 12), None),
        ("4:20pm (Mars/Olympus)", _utc(2026, 10, 12), None),
        ("4:20pm (Europe)", _utc(2026, 10, 12), None),
    ],
)
def test_parse_reset(when, now, want):
    assert parse_reset(when, now) == want


@pytest.mark.parametrize(
    "zone",
    [
        "../../etc/passwd",
        "/etc/localtime",
        "Europe/../../x",
        "Europe/Berlin\x00",
        ".",
        "Europe//Berlin",
    ],
)
def test_parse_reset_bad_zone_never_reaches_zoneinfo(monkeypatch, zone):
    calls = []
    monkeypatch.setattr(zoneinfo, "ZoneInfo", lambda *a: calls.append(a))
    assert parse_reset(f"4:20pm ({zone})", _utc(2026, 10, 12)) is None
    assert calls == []


def test_parse_reset_non_tzif_file(tmp_path):
    (tmp_path / "Bogus").write_text("not a tz file")
    old = zoneinfo.TZPATH
    zoneinfo.reset_tzpath([str(tmp_path)])
    zoneinfo.ZoneInfo.clear_cache()
    try:
        assert parse_reset("4:20pm (Bogus)", _utc(2026, 10, 12)) is None
    finally:
        zoneinfo.reset_tzpath(old)
        zoneinfo.ZoneInfo.clear_cache()


@pytest.mark.parametrize(
    "when",
    ["1" * 60, "Oct " + "1" * 56, "4:20pm (" + "A/" * 26 + ")"],
    ids=["digits", "oct", "zone"],
)
def test_parse_reset_crafted_input_fast(when):
    now = _utc(2026, 10, 12)
    out = assert_not_slower(
        lambda: parse_reset(when, now), lambda: parse_reset("4:20pm (Europe/Berlin)", now)
    )
    assert out is None


def test_parse_reset_long_input_fast():
    now = _utc(2026, 10, 12)
    assert assert_linear(lambda w: parse_reset(w, now), lambda n: "1" * n, 10**4, 10**6) is None


SESSION = "You've hit your session limit · resets 4:20pm (Europe/Berlin)"
WEEKLY = "You've hit your weekly limit · resets Oct 11, 12pm (Europe/Berlin)"
REFUSED = "API Error: Unable to connect to API (ConnectionRefused)"
SOCKET = (
    "API Error: The socket connection was closed unexpectedly. For more information, "
    "pass `verbose: true` in the second argument to fetch()"
)
ECONNREFUSED = (
    "API Error: Connection refused \u2014 a firewall or proxy may be blocking it (ECONNREFUSED)"
)
LITERALS = [
    (SESSION, "quota"),
    (WEEKLY, "quota"),
    (REFUSED, "network"),
    (SOCKET, "network"),
    (ECONNREFUSED, "network"),
]


@pytest.fixture
def cc(monkeypatch):
    from beads_orch.adapters import strategies

    monkeypatch.setattr(strategies, "now_utc", lambda: _utc(2026, 10, 12, 10, 0))
    return strategies.ClaudeCode()


@pytest.mark.parametrize(("line", "cls"), LITERALS)
@pytest.mark.parametrize(
    "shape",
    ["{}", "{}\n", "{}\r\n", "\n  \n{}\r\n\t\r\n \n", "\r\n{}\r\n\r\n"],
)
def test_claude_code_sole_line(cc, line, cls, shape):
    f = cc.classify(shape.format(line), "")
    assert f is not None
    assert f.cls == cls
    assert f.detail == line


def test_claude_code_quota_until(cc):
    f = cc.classify(SESSION, "")
    assert f.until == _utc(2026, 10, 12, 14, 20)
    assert cc.classify(REFUSED, "").until is None


def test_claude_code_unknown_zone(cc):
    f = cc.classify("You've hit your session limit · resets 4:20pm (Mars/Olympus)", "")
    assert f.cls == "quota"
    assert f.until is None


@pytest.mark.parametrize(("line", "cls"), LITERALS)
def test_claude_code_not_sole_line(cc, line, cls):
    assert cc.classify(f"other\n{line}", "") is None
    assert cc.classify(f"{line}\nother", "") is None
    assert cc.classify(f"a\n{line}\nb", "") is None
    assert cc.classify("", line) is None
    assert cc.classify("", "") is None
    assert Generic().classify(line, "") is None
    assert Generic().classify("", line) is None


def test_claude_code_no_match(cc):
    assert cc.classify("API Error: something else", "") is None
    assert cc.classify(f"x {REFUSED}", "") is None


def test_claude_code_econnrefused_exact(cc):
    assert cc.classify(ECONNREFUSED, "").until is None
    for bad in (
        ECONNREFUSED.replace("\u2014", "-"),
        ECONNREFUSED.replace("\u2014", "\u2013"),
        ECONNREFUSED + " extra",
        ECONNREFUSED.replace("a firewall", "the firewall"),
        f"prefix {ECONNREFUSED}",
    ):
        assert cc.classify(bad, "") is None


def test_claude_code_detail_sanitised(cc):
    tail = "\t\x1b[2J‮  \x85"
    ok = "API Error: The socket connection was closed unexpectedly." + "x" * 100 + tail
    f = cc.classify(ok, "")
    assert f is not None
    assert f.detail.isprintable()
    assert len(f.detail) <= 300
    assert f.detail.endswith(" [2J    ")
    assert "·" in cc.classify(SESSION, "").detail


def test_claude_code_detail_capped(cc):
    line = "API Error: The socket connection was closed unexpectedly." + "a" * 200
    assert len(cc.classify(line, "").detail) == len(line) <= 300
    from beads_orch.adapters.strategies import sanitise

    assert len(sanitise("a" * 5000 + "\t")) == 300
    long = "API Error: The socket connection was closed unexpectedly." + "a" * 5000 + "\t\x85"
    assert cc.classify(long, "") is None  # beyond the 200-character tail the line is no match
    out = sanitise(long)
    assert len(out) == 300 and out.isprintable()
    assert sanitise("a\tb‮\x85") == "a b  "


def _fast(cc, make, want):
    f = assert_linear(lambda text: cc.classify(text, ""), make, 10**3, 10**5)
    assert (f.cls if f else None) == want


def test_claude_code_req66_fast(cc):
    _fast(cc, lambda n: "You've hit your session limit · resets " + "a" * n, None)
    _fast(cc, lambda n: "API Error: The socket connection was closed unexpectedly." + "a" * n, None)
    _fast(cc, lambda n: "\n".join([SESSION] * n), None)
    _fast(cc, lambda n: "\n".join([" "] * n + [SESSION]), "quota")


def test_claude_code_command(cc):
    cmd = ["claude", "-p", "{prompt}"]
    assert cc.command(cmd, "hi", "S", False) == ["claude", "-p", "hi", "--session-id", "S"]
    assert cc.command(cmd, "hi", "S", True) == ["claude", "-p", "hi", "--resume", "S"]
    assert cmd == ["claude", "-p", "{prompt}"]


def test_claude_code_env_and_registry(tmp_path, monkeypatch):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    c = strategies.ClaudeCode()
    assert c.env() == {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}
    assert c.env() is not c.env()
    assert c.sessions is True
    assert isinstance(hooks.STRATEGIES["claude-code"], strategies.ClaudeCode)
    cfg = _cfg(tmp_path, 'cmd = ["agent"]')
    cfg.tools["claude"] = {"cmd": ["claude", "-p"]}
    monkeypatch.setattr(config, "C", cfg)
    assert strategies.provider_of("claude") == "anthropic"


_CLAUDE_LITERALS = [
    "You've hit your session limit \u00b7 resets 4:20pm (Europe/Berlin)",
    "You've hit your weekly limit \u00b7 resets Oct 11, 12pm (Europe/Berlin)",
    "API Error: Unable to connect to API (ConnectionRefused)",
    "API Error: The socket connection was closed unexpectedly. For more information, pass "
    "`verbose: true` in the second argument to fetch()",
]


@pytest.mark.parametrize("lit", _CLAUDE_LITERALS)
def test_req90_b_codex_classify_ignores_the_four_claude_literals(lit):
    """REQ-90 (b): each observed Claude literal as the sole line classifies to None."""
    c = hooks.STRATEGIES["codex"]
    assert c.classify(lit, "") is None
    assert c.classify(lit + "\n", "") is None
    assert c.classify("", lit) is None


@pytest.mark.parametrize(
    ("prog", "want"),
    [
        ("codex", "codex"),
        ("/usr/bin/codex", "codex"),
        ("C:\\x\\CODEX.EXE", "codex"),
        ("codex.exe", "codex"),
        ("codex-wrapper", "generic"),
        ("codexx", "generic"),
        ("codex.exe.bak", "generic"),
    ],
)
def test_req90_d_strategy_name_for_codex_programs(prog, want):
    """REQ-90 (d): only a `codex`/`codex.exe` program basename selects the codex strategy."""
    from beads_orch.platform import config

    assert config._strategy_name({"cmd": [prog, "exec", "{prompt}"]}) == want


@pytest.mark.parametrize("prog", ["codex", "/usr/bin/codex", "C:\\x\\CODEX.EXE"])
def test_req90_d_codex_programs_have_openai_provider_and_gpt_family(tmp_path, monkeypatch, prog):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    cfg = _cfg(tmp_path, 'cmd = ["agent"]')
    cfg.tools["cx"] = {"cmd": [prog, "exec", "{prompt}"]}
    monkeypatch.setattr(config, "C", cfg)
    assert strategies.provider_of("cx") == "openai"
    assert strategies.family_of("cx") == "gpt"


@pytest.mark.parametrize("prog", ["codex-wrapper", "codexx"])
def test_req90_d_lookalike_programs_stay_generic(tmp_path, monkeypatch, prog):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    cfg = _cfg(tmp_path, 'cmd = ["agent"]')
    cfg.tools["cx"] = {"cmd": [prog, "exec", "{prompt}"]}
    monkeypatch.setattr(config, "C", cfg)
    assert config.tool_strategy("cx", cfg) == "generic"
    assert strategies.provider_of("cx") == "cx"
    assert strategies.family_of("cx") is None


def test_req90_a_codex_command_with_resume_true_is_exactly_the_template():
    """REQ-90 (a): resume=True adds nothing to the argv; env is empty."""
    c = hooks.STRATEGIES["codex"]
    got = c.command(CODEX_CMD, "P", session="U", resume=True)
    assert got == ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "P"]
    assert "U" not in got and "resume" not in got and "--last" not in got
    assert c.env() == {}


PROBE_FIELDS = ("probe_program", "version_argv", "login_argv", "login_help_word", "login_hint")


def test_probe_attributes_default_to_none():
    class Plain(Strategy):
        pass

    for obj in (Generic(), Plain()):
        assert [getattr(obj, f) for f in PROBE_FIELDS] == [None] * 5


def test_probe_attributes_of_claude_code_and_codex():
    claude = ClaudeCode()
    assert (
        claude.probe_program,
        claude.version_argv,
        claude.login_argv,
        claude.login_help_word,
        claude.login_hint,
    ) == ("claude", ("--version",), ("auth", "status"), "auth", "run `claude auth login`")
    codex = Codex()
    assert (
        codex.probe_program,
        codex.version_argv,
        codex.login_argv,
        codex.login_help_word,
        codex.login_hint,
    ) == ("codex", ("--version",), ("login", "status"), None, "run `codex login`")


def test_effective_family(tmp_path, monkeypatch):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    cfg = _cfg(tmp_path, 'cmd = ["agent"]')
    cfg.tools["claude"] = {"cmd": ["claude", "-p"]}
    cfg.tools["cx"] = {"cmd": ["codex", "exec", "{prompt}"]}
    cfg.tools["cc2"] = {"cmd": ["claude", "-p"], "family": "mine"}
    cfg.tools["q"] = {"cmd": ["agent"], "provider": "qwen"}
    cfg.tools["g"] = {"cmd": ["agent"]}
    monkeypatch.setattr(config, "C", cfg)
    assert strategies.effective_family("claude") == "claude"
    assert strategies.effective_family("cx") == "gpt"
    assert strategies.effective_family("cc2") == "mine"
    assert strategies.effective_family("q") == "qwen"
    assert strategies.effective_family("g") == "g"
    assert strategies.effective_family("nope") == "nope"


def test_effective_family_strategy_default_provider(tmp_path, monkeypatch):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    class P(Strategy):
        name = "generic"
        default_provider = "prov"

    monkeypatch.setitem(hooks.STRATEGIES, "generic", P())
    cfg = _cfg(tmp_path, 'cmd = ["agent"]')
    monkeypatch.setattr(config, "C", cfg)
    assert strategies.effective_family("t") == "prov"


def test_effective_family_uses_given_cfg(tmp_path, monkeypatch):
    from beads_orch.adapters import strategies
    from beads_orch.platform import config

    other = _cfg(tmp_path, 'cmd = ["agent"]')
    other.tools["only-other"] = {"cmd": ["agent"], "family": "fam"}
    monkeypatch.setattr(config, "C", config.Config())
    assert strategies.effective_family("only-other", other) == "fam"
    assert strategies.effective_family("only-other") == "only-other"
