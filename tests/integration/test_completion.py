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
    sub.add_parser("__complete")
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
