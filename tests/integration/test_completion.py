"""`orch completion bash` renders the script from the parser (ADR-0023 Decision 6, REQ-124)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch import cli
from beads_orch.cli import HIDDEN_COMMANDS, build_parser, render_bash

BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None, reason="bash not available")


def subcommands(parser):
    import argparse

    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return sub, [n for n in sub.choices if n not in HIDDEN_COMMANDS]


def run_bash(script: str, tmp_path: Path, env_extra=None):
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    env.update(env_extra or {})
    return subprocess.run(
        [BASH, "--norc", "--noprofile", "-c", script],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        timeout=60,
    )


def test_req124_a_script_lists_public_commands_and_avoids_eval_and_compgen():
    parser = build_parser()
    sub, names = subcommands(parser)
    assert "__complete" in sub.choices
    text = render_bash(parser)
    words = text.split("'")[1::2]
    for name in names:
        assert f"        {name}) _orch_sub" in text
    assert "__complete) " not in text
    assert all("__complete" not in w.split() for w in words)
    assert "eval" not in text
    assert "compgen -W" not in text
    assert "@ORCH_" not in text


def test_req124_d_dynamic_values_are_read_literally():
    text = render_bash(build_parser())
    assert "printf -v q '%q' \"$line\"" in text
    assert "command orch __complete" in text
    assert "complete -o default -F _orch orch" in text


@pytest.mark.parametrize("bad", ["a'b", "a b", "a;b", "a$b", "$(x)", ""])
def test_req124_c_unsafe_subcommand_is_refused(bad):
    parser = build_parser()
    subcommands(parser)[0].add_parser(bad)
    with pytest.raises(ValueError):
        render_bash(parser)


def test_req124_c_unsafe_option_is_refused():
    parser = build_parser()
    subcommands(parser)[0].choices["run"].add_argument("--x$y", action="store_true", help="x")
    with pytest.raises(ValueError):
        render_bash(parser)


def test_req124_c_unsafe_top_option_choice_and_kind_are_refused(monkeypatch):
    parser = build_parser()
    parser.add_argument("--top;", help="x")
    with pytest.raises(ValueError):
        render_bash(parser)
    parser = build_parser()
    subcommands(parser)[0].choices["completion"].add_argument("--w", choices=["a b"], help="x")
    with pytest.raises(ValueError):
        render_bash(parser)
    monkeypatch.setitem(cli.COMPLETE_KINDS, ("approve", "ids"), "a;b")
    with pytest.raises(ValueError):
        render_bash(build_parser())


@needs_bash
def test_subcommands_scenario(tmp_path):
    (tmp_path / "c.bash").write_text(render_bash(build_parser()), encoding="utf-8")
    r = run_bash(
        "source c.bash; COMP_WORDS=(orch ap); COMP_CWORD=1; _orch; printf '%s\\n' \"${COMPREPLY[@]}\"",
        tmp_path,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["approve"]


@needs_bash
def test_options_choices_and_config_skipping(tmp_path):
    (tmp_path / "c.bash").write_text(render_bash(build_parser()), encoding="utf-8")

    def reply(words: str, cword: int) -> list[str]:
        r = run_bash(
            f"source c.bash; COMP_WORDS=({words}); COMP_CWORD={cword}; _orch; "
            "printf '%s\\n' \"${COMPREPLY[@]}\"",
            tmp_path,
        )
        assert r.returncode == 0, r.stderr
        return r.stdout.split()

    assert "--gate" in reply("orch doctor --g", 2)
    assert reply("orch completion ''", 2) == ["bash"]
    assert reply("orch --config x.toml comp", 3) == ["completion"]
    assert reply("orch --config ''", 2) == []
    assert "--config" in reply("orch --c", 1)
    assert reply("orch doctor --only ''", 3) == []


@needs_bash
def test_req124_b_dynamic_values_are_quoted_literal_words(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "orch"
    fake.write_text(
        "#!/bin/sh\n"
        'if [ "$1 $2" = "__complete approve" ]; then\n'
        "  printf '%s\\n' '$(touch x1)' '`touch x2`' 'a;touch x3' 'b c'\n"
        "fi\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    (tmp_path / "c.bash").write_text(render_bash(build_parser()), encoding="utf-8")
    script = (
        "source c.bash; COMP_WORDS=(orch approve ''); COMP_CWORD=2; _orch; "
        'for e in "${COMPREPLY[@]}"; do eval "set -- $e"; printf \'%s\\n\' "$# $1"; done'
    )
    r = run_bash(script, tmp_path, {"PATH": f"{bindir}:{os.environ['PATH']}"})
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        "1 $(touch x1)",
        "1 `touch x2`",
        "1 a;touch x3",
        "1 b c",
    ]
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("x")]


def orch(*args: str, cwd: Path):
    root = Path(cli.__file__).resolve().parents[1]
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd), "PYTHONPATH": str(root)}
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        env=env,
        timeout=60,
    )


def test_completion_bash_exits_zero_outside_a_workspace(tmp_path):
    r = orch("completion", "bash", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "_orch()" in r.stdout
    assert r.stdout == render_bash(build_parser())


def test_completion_other_shell_is_a_usage_error(tmp_path):
    r = orch("completion", "zsh", cwd=tmp_path)
    assert r.returncode == 2


# ------------------------------------------------------------------ orch __complete (REQ-125)

import json  # noqa: E402
import stat  # noqa: E402
import time  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402


@pytest.fixture
def cws(workspace, monkeypatch, tmp_path):
    w = workspace()
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    w.log = log
    w.data = w.sys / ".orchestra"
    w.data.mkdir()
    return w


def complete(ws, kind, cwd=None, env_extra=None):
    env = os.environ | (env_extra or {})
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "__complete", kind],
        cwd=cwd or ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=60,
    )


def lines(r):
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""
    return r.stdout.splitlines()


def put_questions(ws, *items):
    qdir = ws.data / "questions"
    qdir.mkdir(exist_ok=True)
    for n, q in enumerate(items):
        (qdir / f"{n}.json").write_text(json.dumps(q), encoding="utf-8")


def bd_verbs(ws):
    if not ws.log.exists():
        return []
    return [json.loads(x)["argv"][0] for x in ws.log.read_text().splitlines()]


def ready(ws, n=2):
    ids = []
    for i in range(n):
        t = ws.bd("csaf-toolkit", "create", f"T{i}", "-t", "task", "-l", "ready-to-merge")
        ids.append(t["id"])
    ws.bd("csaf-toolkit", "create", "other", "-t", "task")
    return ids


def test_complete_question_ids_skip_answered(cws):
    put_questions(
        cws,
        {"id": "q1", "db": "d", "blocks": "x"},
        {"id": "q2", "db": "d", "blocks": "x"},
        {"id": "q3", "db": "d", "blocks": "x", "answer": "yes"},
    )
    assert lines(complete(cws, "questions")) == ["q1", "q2"]


@pytest.mark.parametrize("kind", ["questions", "approve", "paused", "prompts", "changes", "nope"])
def test_complete_outside_a_workspace_prints_nothing(tmp_path, kind):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    root = Path(cli.__file__).resolve().parents[1]
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "__complete", kind],
        cwd=elsewhere,
        capture_output=True,
        text=True,
        env=env | {"PYTHONPATH": str(root)},
        timeout=60,
    )
    assert r.returncode == 0 and r.stderr == ""
    if kind == "prompts":
        assert r.stdout.splitlines()[-1] == "all"
    else:
        assert r.stdout == ""


def test_complete_approve_lists_ready_and_caches(cws):
    ids = ready(cws)
    before = {p.name for p in cws.data.iterdir()}
    cws.log.unlink(missing_ok=True)
    assert lines(complete(cws, "approve")) == ids
    assert set(bd_verbs(cws)) == {"list"}
    calls = len(bd_verbs(cws))
    assert lines(complete(cws, "approve")) == ids
    assert len(bd_verbs(cws)) == calls
    new = {p.name for p in cws.data.iterdir()} - before
    assert new == {"completion-approve.json"}
    mode = stat.S_IMODE((cws.data / "completion-approve.json").stat().st_mode)
    assert mode == 0o600


def test_complete_approve_cache_expires_and_is_per_config(cws):
    ids = ready(cws)
    cache = cws.data / "completion-approve.json"
    stale = {"v": 1, "config": str(cws.sys / "orch.toml"), "time": time.time() - 60, "ids": ["old"]}
    cache.write_text(json.dumps(stale))
    assert lines(complete(cws, "approve")) == ids
    for bad in (
        {"v": 2, "config": str(cws.sys / "orch.toml"), "time": time.time(), "ids": ["old"]},
        {"v": 1, "config": "/else", "time": time.time(), "ids": ["old"]},
        {"v": 1, "config": str(cws.sys / "orch.toml"), "time": time.time() + 60, "ids": ["old"]},
        {"v": 1, "config": str(cws.sys / "orch.toml"), "time": "now", "ids": ["old"]},
        {"v": 1, "config": str(cws.sys / "orch.toml"), "time": time.time(), "ids": "old"},
        {"v": 1, "config": str(cws.sys / "orch.toml"), "time": time.time(), "ids": [1]},
        [1],
    ):
        cache.write_text(json.dumps(bad))
        assert lines(complete(cws, "approve")) == ids


def test_complete_paused_prompts_changes_and_unknown(cws):
    now = datetime.now(UTC)
    (cws.data / "state.json").write_text(
        json.dumps(
            {
                "paused": {
                    "future": {"until": (now + timedelta(hours=1)).isoformat()},
                    "past": {"until": (now - timedelta(hours=1)).isoformat()},
                    "none": {},
                }
            }
        )
    )
    assert sorted(lines(complete(cws, "paused"))) == ["future", "none"]
    got = lines(complete(cws, "prompts"))
    assert got[-1] == "all" and "worker.md" in got
    for repo, names in (
        ("csaf-toolkit", ["beta", "alpha", "archive", "bad name", "a..b", ".hidden"]),
        ("csaf-pipeline", ["alpha", "gamma"]),
    ):
        for n in names:
            (cws.root / repo / "openspec" / "changes" / n).mkdir(parents=True)
    (cws.root / "csaf-toolkit" / "openspec" / "changes" / "afile").write_text("x")
    assert lines(complete(cws, "changes")) == ["alpha", "beta", "gamma"]
    assert complete(cws, "nope").stdout == ""
    assert complete(cws, "paused", env_extra={"X": "1"}).returncode == 0


def test_req125_a_e_no_plugin_is_loaded_and_only_list_is_called(workspace, monkeypatch, tmp_path):
    marker = tmp_path / "marker"
    ws = workspace(plugin_files=["plugins/m.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "m.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    data = ws.sys / ".orchestra"
    data.mkdir()
    for kind in ("questions", "approve", "paused", "prompts", "changes"):
        assert complete(ws, kind).returncode == 0
    assert not marker.exists()
    verbs = {json.loads(x)["argv"][0] for x in log.read_text().splitlines()}
    assert verbs == {"list"}


def test_req125_b_unprintable_long_and_non_string_values_are_dropped(cws, tmp_path):
    put_questions(
        cws,
        {"id": "q\x1b[2J"},
        {"id": "a\nb"},
        {"id": "x" * 300},
        {"id": 5},
        {"id": "q1"},
    )
    assert lines(complete(cws, "questions")) == ["q1"]
    cache = cws.data / "completion-approve.json"
    cache.write_text(
        json.dumps(
            {
                "v": 1,
                "config": str((cws.sys / "orch.toml").resolve()),
                "time": time.time(),
                "ids": ["bad\x1b[2J", "$(touch x)", "ok"],
            }
        )
    )
    r = complete(cws, "approve")
    assert lines(r) == ["$(touch x)", "ok"]
    assert not (cws.sys / "x").exists() and not (tmp_path / "x").exists()


def test_req125_c_every_failure_is_silent(cws):
    put_questions(cws, {"id": "q1"})
    (cws.data / "state.json").write_text("[")
    assert lines(complete(cws, "paused")) == []
    assert lines(complete(cws, "approve", env_extra={"FAKE_BD_FAIL": "list"})) == []
    toml = cws.sys / "orch.toml"
    toml.write_text("[[[")
    for kind in ("questions", "approve", "paused", "changes"):
        assert lines(complete(cws, kind)) == []


def test_req125_d_missing_data_dir_stays_absent(cws):
    ids = ready(cws)
    cws.data.rmdir()
    assert lines(complete(cws, "approve")) == ids
    assert not cws.data.exists()


def _in_process(ws, monkeypatch, kind):
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr(sys, "argv", ["orch"])
    cli.main(["__complete", kind])


def test_req125_d_preplanted_tmp_symlink_is_not_followed(cws, monkeypatch, capsys):
    ids = ready(cws)
    target = cws.root / "victim"
    target.write_text("keep")
    monkeypatch.setattr(os, "getpid", lambda: 4242)
    (cws.data / "completion-approve.json.4242.tmp").symlink_to(target)
    _in_process(cws, monkeypatch, "approve")
    assert capsys.readouterr().out.splitlines() == ids
    assert target.read_text() == "keep"
    assert not (cws.data / "completion-approve.json").exists()


def test_req125_d_oversized_cache_is_ignored(cws):
    ids = ready(cws)
    cache = cws.data / "completion-approve.json"
    body = {
        "v": 1,
        "config": str((cws.sys / "orch.toml").resolve()),
        "time": time.time(),
        "ids": ["old"],
        "pad": "p" * (5 << 20),
    }
    cache.write_text(json.dumps(body))
    assert lines(complete(cws, "approve")) == ids


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs POSIX FIFOs")
def test_req125_d_fifo_cache_is_ignored_without_blocking(cws):
    ids = ready(cws)
    os.mkfifo(cws.data / "completion-approve.json")
    assert lines(complete(cws, "approve")) == ids
