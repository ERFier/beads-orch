"""The doctor check registry: registration, running, containment and cleaning (ADR-0023 D1)."""

from __future__ import annotations

import pytest

from beads_orch.app import doctor
from beads_orch.app.doctor import Check, Context, Line, Result, checks, make_context, register, run
from beads_orch.platform.config import Config


@pytest.fixture(autouse=True)
def registry():
    saved = list(doctor._REGISTRY)
    doctor._REGISTRY.clear()
    yield
    doctor._REGISTRY[:] = saved


_CFG = object()


def ctx(repos=(), tools=(), cfg=_CFG):
    return Context(cfg=cfg, config_error=None, repos=tuple(repos), tools=tuple(tools))


def host(fn, name="n", **kw):
    return register(Check(name, "host", fn, **kw))


def test_register_returns_check_and_keeps_order_and_copy():
    a = host(lambda c: [], "a")
    b = host(lambda c: [], "b")
    assert a.name == "a"
    assert checks() == [a, b]
    checks().clear()
    assert checks() == [a, b]


@pytest.mark.parametrize(
    "check",
    [
        Check("Bad Name", "host", lambda c: []),
        Check("n", "net", lambda c: []),
        Check("n", "host", lambda c: [], flag="x"),
    ],
)
def test_register_rejects_bad_values(check):
    with pytest.raises(ValueError):
        register(check)
    assert checks() == []


def test_register_rejects_duplicate():
    host(lambda c: [])
    with pytest.raises(ValueError, match="doctor check 'n' is already registered"):
        host(lambda c: [])


def test_scopes_and_labels():
    host(lambda c: [Result("ok", "fine")])
    assert run(ctx()) == [Line("n", "n", "ok", "fine", "")]
    doctor._REGISTRY.clear()
    register(Check("n", "repo", lambda c: [Result("ok", c.item)]))
    assert [x.label for x in run(ctx(repos=("a", "b")))] == ["n:a", "n:b"]
    doctor._REGISTRY.clear()
    register(Check("n", "tool", lambda c: [Result("warn", c.item, "h")]))
    assert run(ctx(tools=("t",))) == [Line("n", "n:t", "warn", "t", "h")]


def test_empty_list_prints_nothing():
    host(lambda c: [])
    assert run(ctx()) == []


def test_only_selects_and_unknown_raises():
    host(lambda c: [Result("ok", "a")], "a")
    host(lambda c: [Result("ok", "b")], "b")
    assert [x.check for x in run(ctx(), only=["b"])] == ["b"]
    assert [x.check for x in run(ctx(), only=[])] == []
    with pytest.raises(KeyError, match="nope"):
        run(ctx(), only=["nope"])


def test_flags_and_ctx_values():
    seen = []

    def fn(c):
        seen.append((c.deep, c.live))
        return [Result("ok", "x")]

    host(fn, "g", flag="gate")
    host(fn, "l", flag="live")
    assert run(ctx()) == []
    assert [x.check for x in run(ctx(), deep=True)] == ["g"]
    assert [x.check for x in run(ctx(), live=True)] == ["l"]
    seen.clear()
    run(ctx(), deep=True, live=True)
    assert seen == [(True, True), (True, True)]


def test_needs_config():
    host(lambda c: [Result("ok", "x")], "a")
    host(lambda c: [Result("ok", "y")], "b", needs_config=False)
    assert [x.check for x in run(ctx(cfg=None))] == ["b"]
    assert [x.check for x in run(ctx())] == ["a", "b"]


def test_req118_b_exceptions_are_contained():
    def boom(c):
        raise RuntimeError("boom")

    host(boom, "a")
    host(lambda c: [Result("ok", "fine")], "b")
    assert run(ctx()) == [
        Line("a", "a", "fail", "check raised RuntimeError: boom", ""),
        Line("b", "b", "ok", "fine", ""),
    ]

    def first_fails(c):
        if c.item == "r1":
            raise ValueError("bad")
        return [Result("ok", "fine")]

    register(Check("r", "repo", first_fails))
    got = run(ctx(repos=("r1", "r2")), only=["r"])
    assert got == [
        Line("r", "r:r1", "fail", "check raised ValueError: bad", ""),
        Line("r", "r:r2", "ok", "fine", ""),
    ]


@pytest.mark.parametrize(
    "value",
    [
        None,
        "ok",
        [("ok", "x")],
        [Result("pass", "x")],
        [Result("ok", 5)],
        [Result("ok", "x", None)],
    ],
)
def test_req118_c_invalid_results(value):
    host(lambda c: value)
    assert run(ctx()) == [Line("n", "n", "fail", "check returned an invalid result", "")]


def test_req118_d_output_is_cleaned_and_cut():
    host(lambda c: [Result("warn", "a\x1b[2Jb\nc\x9b", "\x1b]52;c;eA==\x07")])
    register(Check("r", "repo", lambda c: [Result("ok", "x")]))
    got = run(ctx(repos=("r\x1b[31m",)))
    assert got[0].message == "a?[2Jb?c?"
    assert got[0].hint == "?]52;c;eA==?"
    assert got[1].label == "r:r?[31m"
    for line in got:
        for field in line:
            assert all(0x20 <= ord(ch) < 0x7F or ord(ch) > 0x9F for ch in field)


def test_req118_d_lengths():
    host(lambda c: [Result("fail", "m" * 1000, "h" * 1000)])
    register(Check("r", "repo", lambda c: [Result("ok", "x")]))
    got = run(ctx(repos=("i" * 500,)))
    assert (len(got[0].message), len(got[0].hint)) == (300, 200)
    assert got[1].label == "r:" + "i" * 100


def test_report_gets_each_line_in_order():
    host(lambda c: [Result("ok", "1"), Result("warn", "2")])
    seen = []
    got = run(ctx(), report=seen.append)
    assert seen == got and len(got) == 2


def test_make_context_without_config():
    c = make_context(None, "boom")
    assert (c.cfg, c.config_error, c.repos, c.tools) == (None, "boom", (), ())


def test_make_context_with_config(tmp_path, monkeypatch):
    p = tmp_path / "orch.toml"
    p.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\nlevel = "system"\n'
        '[repos.other]\npath = "o"\n[tools.a]\nstrategy = "claude-code"\n'
        '[tools.b]\nstrategy = "claude-code"\n'
        '[roles.x]\ntool = "a"\n[roles.y]\ntools = ["b", "a"]\n[roles.z]\n',
        encoding="utf-8",
    )
    cfg = Config().load(p)
    monkeypatch.setattr("beads_orch.app.doctor.all_dbs", lambda: ["sys", "other"])
    c = make_context(cfg)
    assert c.cfg is cfg
    assert c.repos == ("sys", "other")
    assert c.tools == ("a", "b")


def _builtin(name):
    return next(c for c in doctor._BUILTINS if c.name == name)


def _cfg(**kw):
    from types import SimpleNamespace

    base = {"roles": {}, "tools": {}, "repos": {}, "gate_shell": ["bash", "-lc"]}
    return SimpleNamespace(**{**base, **kw})


def test_programs_and_gate_shell_are_registered_host_checks():
    names = [c.name for c in doctor._BUILTINS]
    assert names.index("programs") < names.index("gate-shell")
    for name in ("programs", "gate-shell"):
        c = _builtin(name)
        assert (c.scope, c.needs_config, c.flag) == ("host", True, None)
        assert c.doc


def test_prompts_dir_is_registered_host_check():
    c = _builtin("prompts-dir")
    assert (c.scope, c.needs_config, c.flag) == ("host", True, None)
    assert c.doc


def test_programs_missing_bd_fails_with_hint(monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda p, *a, **k: None if p == "bd" else f"/bin/{p}")
    register(_builtin("programs"))
    lines = run(ctx(cfg=_cfg()), only=["programs"])
    assert lines == [
        Line(
            "programs",
            "programs",
            "fail",
            "bd: not found on PATH (bd)",
            "install bd or add its directory to PATH",
        )
    ]


def test_programs_all_found_reports_count_and_labels_tools(monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda p, *a, **k: f"/bin/{p}")
    register(_builtin("programs"))
    cfg = _cfg(
        roles={"dev": {"tool": "t"}},
        tools={"t": {"cmd": ["agent-x"]}},
        repos={"r": {"openspec_validate": "openspec validate"}},
    )
    lines = run(ctx(cfg=cfg), only=["programs"])
    assert [(x.status, x.message) for x in lines] == [("ok", "4 programs found")]


def test_programs_cmd_shim_warns_after_ok(monkeypatch):
    import shutil

    monkeypatch.setattr(
        shutil, "which", lambda p, *a, **k: "C:/b/x.cmd" if p == "agent-x" else f"/bin/{p}"
    )
    register(_builtin("programs"))
    cfg = _cfg(roles={"dev": {"tool": "t"}}, tools={"t": {"cmd": ["agent-x"]}})
    lines = run(ctx(cfg=cfg), only=["programs"])
    assert [x.status for x in lines] == ["ok", "warn"]
    assert lines[1].message.startswith("tool:t, role:dev resolves to 'C:/b/x.cmd'")


def test_gate_shell_not_found_fails_with_hint(monkeypatch):
    monkeypatch.setattr(doctor, "resolve_gate_shell", lambda g: None)
    register(_builtin("gate-shell"))
    [line] = run(ctx(cfg=_cfg(gate_shell=["nosh", "-c"])), only=["gate-shell"])
    assert (line.status, line.message) == ("fail", "gate shell nosh: not found")
    assert line.hint


def test_gate_shell_probe_failure_and_success(monkeypatch):
    seen = []
    monkeypatch.setattr(doctor, "resolve_gate_shell", lambda g: "/bin/sh")
    monkeypatch.setattr(doctor, "_shell_probe", lambda argv: seen.append(argv) or ["bad cwd"])
    register(_builtin("gate-shell"))
    lines = run(ctx(cfg=_cfg(gate_shell=["sh", "-c"])), only=["gate-shell"])
    assert seen == [["/bin/sh", "-c"]]
    assert [(x.status, x.message) for x in lines] == [
        ("ok", "gate shell is /bin/sh"),
        ("fail", "bad cwd"),
    ]
    assert lines[1].hint == "set [general] gate_shell to a shell that keeps the working directory"
    monkeypatch.setattr(doctor, "_shell_probe", lambda argv: [])
    assert [x.status for x in run(ctx(cfg=_cfg()), only=["gate-shell"])] == ["ok"]


def test_shell_probe_runs_through_the_subprocess_module_attribute(monkeypatch):
    from types import SimpleNamespace

    calls = []

    def fake(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(doctor.subprocess, "run", fake)
    [msg] = doctor._shell_probe(["sh", "-c"])
    assert calls == [["sh", "-c", "test -f .orch-preflight"]]
    assert msg.startswith("gate shell sh: ignores working directory (probe dir: '")


def test_req118_a_rejects_bad_name_scope_flag_and_duplicates():
    for bad in (
        Check("Bad Name", "host", lambda c: []),
        Check("n", "net", lambda c: []),
        Check("n", "host", lambda c: [], flag="x"),
    ):
        with pytest.raises(ValueError):
            register(bad)
    assert checks() == []
    host(lambda c: [], "python")
    with pytest.raises(ValueError, match="doctor check 'python' is already registered"):
        host(lambda c: [], "python")


def test_req118_a_plugin_style_builtin_name_is_rejected_and_builtins_come_first():
    doctor._REGISTRY[:] = list(doctor._BUILTINS)
    with pytest.raises(ValueError, match="'programs'"):
        host(lambda c: [], "programs")
    with pytest.raises(ValueError, match="'gate-shell'"):
        host(lambda c: [], "gate-shell")
    plugin = host(lambda c: [], "plug")
    got = checks()
    assert got[: len(doctor._BUILTINS)] == list(doctor._BUILTINS)
    assert got[-1] is plugin


def test_req118_b_raising_check_does_not_stop_later_checks_and_items():
    def boom(c):
        raise RuntimeError("boom")

    host(boom, "a")
    register(Check("r", "repo", lambda c: boom(c) if c.item == "r1" else [Result("ok", "ok2")]))
    host(lambda c: [Result("ok", "last")], "z")
    got = run(ctx(repos=("r1", "r2")))
    assert [(x.label, x.status) for x in got] == [
        ("a", "fail"),
        ("r:r1", "fail"),
        ("r:r2", "ok"),
        ("z", "ok"),
    ]
    assert got[0].message == "check raised RuntimeError: boom"


def test_req118_b_exception_message_is_cleaned_and_cut():
    def boom(c):
        raise RuntimeError("x\x1b[2J" + "y" * 1000)

    host(boom)
    (line,) = run(ctx())
    assert line.message.startswith("check raised RuntimeError: x?[2J")
    assert len(line.message) == 300


def test_req118_c_mixed_list_flags_only_the_invalid_element():
    host(lambda c: [Result("ok", "good"), Result("pass", "bad"), Result("warn", "also", "h")])
    got = run(ctx())
    assert [(x.status, x.message) for x in got] == [
        ("ok", "good"),
        ("fail", "check returned an invalid result"),
        ("warn", "also"),
    ]


@pytest.mark.parametrize("value", [(), {}, iter([Result("ok", "x")]), 0, b"x", object()])
def test_req118_c_other_non_list_returns_never_raise(value):
    host(lambda c: value)
    assert run(ctx()) == [Line("n", "n", "fail", "check returned an invalid result", "")]


def test_req118_d_c1_range_and_hint_are_cleaned():
    host(lambda c: [Result("warn", "a\x7fb\x80c\x9fd", "h\r\ni")])
    (line,) = run(ctx())
    assert (line.message, line.hint) == ("a?b?c?d", "h??i")


def test_req118_d_tool_item_and_long_label_item_are_cleaned_and_cut():
    register(Check("t", "tool", lambda c: [Result("ok", "x")]))
    got = run(ctx(tools=("t\x1b]0;x\x07", "k" * 500)))
    assert got[0].label == "t:t?]0;x?"
    assert got[1].label == "t:" + "k" * 100


def test_python_check_ok_and_fail(monkeypatch):
    import sys

    (ok,) = doctor._python(ctx())
    assert ok.status == "ok"
    assert ok.message.startswith("Python ") and sys.executable in ok.message
    monkeypatch.setattr(sys, "version_info", (3, 10, 0))
    (bad,) = doctor._python(ctx())
    assert bad.status == "fail" and bad.hint == "install Python 3.11 or newer"


def test_config_check_fail_and_ok():
    (bad,) = doctor._config(make_context(None, "boom"))
    assert bad == Result("fail", "boom", "fix orch.toml or pass --config")
    (bare,) = doctor._config(make_context(None))
    assert bare.status == "fail" and bare.hint == "fix orch.toml or pass --config"
    cfg = Config()
    cfg.path = "/x/orch.toml"
    (ok,) = doctor._config(Context(cfg=cfg, config_error=None, repos=(), tools=()))
    assert ok == Result("ok", "/x/orch.toml")


def test_builtins_order_and_flags():
    names = [c.name for c in doctor._BUILTINS]
    assert names[:5] == ["python", "install", "config", "config-layers", "git"]
    by = {c.name: c for c in doctor._BUILTINS}
    assert not any(
        by[n].needs_config for n in ("python", "install", "config", "config-layers", "git")
    )
    assert all(by[n].doc for n in ("python", "install", "config", "config-layers", "git"))


def test_gate_target_is_registered_after_gate():
    names = [c.name for c in doctor._BUILTINS]
    assert names.index("gate-target") == names.index("gate") + 1
    c = _builtin("gate-target")
    assert (c.scope, c.flag, c.needs_config) == ("repo", None, True)
    assert c.doc


def _gate_target_ctx(repo, general):
    return Context(
        cfg=_cfg(repos={"r": repo}, general=general),
        config_error=None,
        repos=("r",),
        tools=(),
        item="r",
    )


def test_gate_target_warns_when_journal_is_off():
    ctx = _gate_target_ctx({"gate_target_s": 300}, {"journal": False})
    assert doctor._gate_target(ctx) == [
        Result(
            "warn",
            "gate_target_s is set but [general] journal = false; the gate target has no data",
            "set [general] journal = true or remove gate_target_s from [repos.r]",
        )
    ]


def test_gate_target_ok_with_window_and_default_window():
    ctx = _gate_target_ctx({"gate_target_s": 300, "gate_target_window": 5}, {"journal": True})
    assert doctor._gate_target(ctx) == [Result("ok", "gate target 300 s over 5 gates")]
    ctx = _gate_target_ctx({"gate_target_s": 300}, {})
    assert doctor._gate_target(ctx) == [Result("ok", "gate target 300 s over 10 gates")]


def test_gate_target_unset_is_ok():
    for repo in ({}, {"gate_target_s": None}):
        ctx = _gate_target_ctx(repo, {"journal": False})
        assert doctor._gate_target(ctx) == [Result("ok", "no gate target")]


def test_config_warns_for_non_builtin_pipeline_steps():
    cfg = _cfg(
        path="/x/orch.toml",
        pipelines={"r": {"steps": ["release", "custom-step", "command:build"]}},
    )
    ctx = Context(cfg=cfg, config_error=None, repos=("r",), tools=())

    assert doctor._config(ctx) == [
        Result("ok", str(cfg.path)),
        Result(
            "warn",
            "pipeline step 'custom-step' in 'r' is not a built-in step kind "
            "(plugin step kinds are not checked by the config check)",
            "check the step name or its plugin's step-kind registration",
        ),
    ]
