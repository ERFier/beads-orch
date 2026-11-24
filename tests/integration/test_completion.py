"""Tab completion runs through argcomplete from the parser (ADR-0077; REQ-124, REQ-125, REQ-373)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import argcomplete
import pytest

import beads_orch
from beads_orch.app.cli import common as cli
from beads_orch.app.cli import parser as cli_parser
from beads_orch.app.cli.common import HIDDEN_COMMANDS

pytestmark = pytest.mark.component("ops")

BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None, reason="bash not available")
ROOT = Path(beads_orch.__file__).resolve().parents[1]  # src/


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


def orch(*args: str, cwd: Path):
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd), "PYTHONPATH": str(ROOT)}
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
    assert "complete" in r.stdout and "orch" in r.stdout
    assert r.stdout == argcomplete.shellcode(  # noqa: S604
        ["orch"], shell="bash", complete_arguments=["-o", "nospace"], argcomplete_script="orch"
    )


def test_completion_other_shell_is_a_usage_error(tmp_path):
    r = orch("completion", "tcsh", cwd=tmp_path)
    assert r.returncode == 2


def test_req124_a_d_script_runs_only_orch_evals_no_value_and_offers_no_hidden_command(tmp_path):
    out = orch("completion", "bash", cwd=tmp_path).stdout
    code = [x for x in out.splitlines() if not x.lstrip().startswith("#")]
    assert not any(re.search(r"\beval\b", x) for x in code)
    assert 'local script="orch"' in [x.strip() for x in code]
    assert "${script:-$1}" in "\n".join(code)
    assert "__complete" not in out


def test_req124_d_hidden_commands_are_excluded_from_tab(monkeypatch):
    seen = {}
    monkeypatch.setattr(argcomplete, "autocomplete", lambda parser, **kw: seen.update(kw))
    _patched = frozenset({"secret", "other"})
    monkeypatch.setattr("beads_orch.app.cli.common.HIDDEN_COMMANDS", _patched)
    monkeypatch.setattr("beads_orch.app.cli.parser.HIDDEN_COMMANDS", _patched)
    cli_parser._complete_on_tab(cli_parser.build_parser())
    assert seen["exclude"] == ["other", "secret"]


def test_req124_d_tab_offers_no_hidden_command(cws):
    assert not set(HIDDEN_COMMANDS) & set(tab(cws, "orch "))


@pytest.mark.parametrize("line", ["orch accept ", "orch accept backlog "])
def test_tab_after_an_unknown_subcommand_offers_nothing(cws, line):
    # beads-orch-zj9a: argcomplete fell back to the top-level commands here
    assert tab(cws, line) == []


def test_quoted_config_path_with_spaces_keeps_the_candidates(cws):
    # beads-orch-zj9a: the quoted value is one word, so the subcommand after it still counts
    put_ranking(cws)
    set_autonomy(cws, 1)
    cfg = cws.sys / "my orch.toml"  # the same workspace under a name with a space
    cfg.write_text((cws.sys / "orch.toml").read_text(), encoding="utf-8")
    assert tab(cws, f"orch --config '{cfg}' candidates accept ") == ["1", "2", "all"]


# ------------------------------------------------------------------ Tab (REQ-124, REQ-125)


@pytest.fixture
def cws(workspace, monkeypatch, tmp_path):
    w = workspace()
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    w.log = log
    w.data = w.sys / ".orchestra"
    w.data.mkdir()
    return w


def tab(ws, line, shell="bash", cwd=None, env_extra=None, base=None):
    """The candidates argcomplete offers for `line` with the cursor at its end.

    Options are only returned when the word being completed starts with `-`.
    """
    out = Path(base or ws.root.parent) / f"tab-{time.monotonic_ns()}.txt"
    env = os.environ | {
        "_ARGCOMPLETE": "1",
        "COMP_LINE": line,
        "COMP_POINT": str(len(line)),
        "_ARGCOMPLETE_SHELL": shell,
        "ARGCOMPLETE_USE_TEMPFILES": "1",
        "_ARGCOMPLETE_STDOUT_FILENAME": str(out),
        "PYTHONPATH": str(ROOT),
    }
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch"],
        cwd=cwd or ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env | (env_extra or {}),
        timeout=60,
    )
    assert r.stderr == ""
    assert r.returncode == 0
    text = out.read_text(encoding="utf-8") if out.exists() else ""
    found = [c.strip() for c in text.split("\013") if c.strip()]
    if line.rsplit(" ", 1)[-1].startswith("-"):
        return found
    return [c for c in found if not c.startswith("-")]  # always-offered options are not values


def put_questions(ws, *items):
    qdir = ws.data / "questions"
    qdir.mkdir(exist_ok=True)
    for n, q in enumerate(items):
        # the question store keys a question by its db and id, as every stored question has
        (qdir / f"{n}.json").write_text(json.dumps({"db": "r", **q}), encoding="utf-8")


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


def cache_file(ws):
    return ws.data / "completion-approve.json"


def write_cache(ws, age=0, ids=("old",), config=None):
    cache_file(ws).write_text(
        json.dumps(
            {
                "v": 1,
                "config": config or str((ws.sys / "orch.toml").resolve()),
                "time": time.time() - age,
                "ids": list(ids),
            }
        )
    )


def test_subcommands_scenario(cws):
    assert tab(cws, "orch ap") == ["approve"]


def test_options_of_a_nested_action_scenario(cws):
    assert "--repo" in tab(cws, "orch decisions accept --")


def test_no_file_fallback_scenario(cws):
    (cws.sys / "notes.md").write_text("x")
    assert tab(cws, "orch answer ") == []


def test_req373_free_text_completes_nothing(cws):
    (cws.sys / "notes.md").write_text("x")
    assert tab(cws, "orch pause --reason ") == []


def test_req373_path_argument_completes_files(cws):
    (cws.sys / "notes.md").write_text("x")
    assert tab(cws, "orch plan --spec no") == ["notes.md"]


def test_candidates_and_pipeline_complete_json_and_actions(cws):
    assert tab(cws, "orch candidates ") == ["rank", "accept", "pin"]
    assert tab(cws, "orch candidates --j") == ["--json"]
    assert tab(cws, "orch pipeline ") == ["start", "pause", "resume", "skip"]
    assert tab(cws, "orch pipeline --j") == ["--json"]


def test_options_choices_and_config_skipping(cws):
    assert "--gate" in tab(cws, "orch doctor --g")
    assert tab(cws, "orch questions --t") == ["--triaged"]
    assert set(tab(cws, "orch completion ")) == {"bash", "zsh", "fish"}
    assert tab(cws, "orch --config x.toml comp") == ["completion"]
    assert "--config" in tab(cws, "orch --c")


# Question ids


def test_question_ids_skip_answered(cws):
    put_questions(
        cws,
        {"id": "q1", "db": "d", "blocks": "x"},
        {"id": "q2", "db": "d", "blocks": "x"},
        {"id": "q3", "db": "d", "blocks": "x", "answer": "yes"},
    )
    assert tab(cws, "orch answer ") == ["q1", "q2"]
    assert tab(cws, "orch answer q2") == ["q2"]


def test_typed_config_is_honoured(cws, tmp_path):
    put_questions(cws, {"id": "q1"})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    line = f"orch --config {cws.sys / 'orch.toml'} answer "
    assert tab(cws, line, cwd=elsewhere) == ["q1"]


@pytest.mark.parametrize(
    "line", ["orch answer ", "orch approve ", "orch unpause ", "orch plan --change ", "orch pause "]
)
def test_no_workspace_scenario_offers_nothing(tmp_path, line):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    ws = type("W", (), {"root": tmp_path / "x", "sys": elsewhere})()
    assert tab(ws, line, env_extra={"HOME": str(tmp_path)}, base=tmp_path) == []


def test_no_workspace_still_offers_prompt_names(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    ws = type("W", (), {"root": tmp_path / "x", "sys": elsewhere})()
    got = tab(ws, "orch prompts --copy ", env_extra={"HOME": str(tmp_path)}, base=tmp_path)
    assert got[-1] == "all" and "worker.md" in got
    assert tab(ws, "orch prompts --copy wor", base=tmp_path) == ["worker.md"]


def test_approve_lists_ready_and_caches(cws):
    ids = ready(cws)
    before = {p.name for p in cws.data.iterdir()}
    cws.log.unlink(missing_ok=True)
    assert tab(cws, "orch approve ") == ids
    assert set(bd_verbs(cws)) == {"list"}
    calls = len(bd_verbs(cws))
    assert tab(cws, "orch approve ") == ids
    assert len(bd_verbs(cws)) == calls
    assert {p.name for p in cws.data.iterdir()} - before == {"completion-approve.json"}
    assert stat.S_IMODE(cache_file(cws).stat().st_mode) == 0o600


def test_approve_cache_expires_and_is_per_config(cws):
    ids = ready(cws)
    write_cache(cws, age=60)
    assert tab(cws, "orch approve ") == ids
    now = time.time()
    good = str(cws.sys / "orch.toml")
    for bad in (
        {"v": 2, "config": good, "time": now, "ids": ["old"]},
        {"v": 1, "config": "/else", "time": now, "ids": ["old"]},
        {"v": 1, "config": good, "time": now + 60, "ids": ["old"]},
        {"v": 1, "config": good, "time": "now", "ids": ["old"]},
        {"v": 1, "config": good, "time": now, "ids": "old"},
        {"v": 1, "config": good, "time": now, "ids": [1]},
        [1],
    ):
        cache_file(cws).write_text(json.dumps(bad))
        assert tab(cws, "orch approve ") == ids


def test_paused_providers_prompts_and_changes(cws):
    config = (cws.sys / "orch.toml").read_text(encoding="utf-8")
    config = config.replace("[tools.fake]\ncmd =", '[tools.fake]\nprovider = "zeta"\ncmd =')
    config = config.replace("[tools.qwen]\ncmd =", '[tools.qwen]\nprovider = "alpha"\ncmd =')
    (cws.sys / "orch.toml").write_text(config, encoding="utf-8")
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
    assert sorted(tab(cws, "orch unpause ")) == ["future", "none"]
    assert tab(cws, "orch pause ") == ["alpha", "zeta"]
    got = tab(cws, "orch prompts --copy ")
    assert got[-1] == "all" and "worker.md" in got
    for repo, names in (
        ("csaf-toolkit", ["beta", "alpha", "archive", "bad name", "a..b", ".hidden"]),
        ("csaf-pipeline", ["alpha", "gamma"]),
    ):
        for n in names:
            (cws.root / repo / "openspec" / "changes" / n).mkdir(parents=True)
    (cws.root / "csaf-toolkit" / "openspec" / "changes" / "afile").write_text("x")
    for line in ("orch plan --change ", "orch expedite --change ", "orch unexpedite --change "):
        assert tab(cws, line) == ["alpha", "beta", "gamma"]


def repo_option_paths():
    """Every subcommand path (as a command line) that has a `--repo` or `--db` option."""
    found = []

    def walk(parser, path):
        for act in parser._actions:
            if isinstance(act, argparse._SubParsersAction):
                for name, sub in act.choices.items():
                    if name not in HIDDEN_COMMANDS:
                        walk(sub, [*path, name])
            elif {"--repo", "--db"} & set(act.option_strings):
                found.extend(
                    (" ".join(path), o) for o in act.option_strings if o in ("--repo", "--db")
                )

    walk(cli_parser.build_parser(), [])
    return found


@pytest.mark.parametrize(("path", "option"), repo_option_paths())
def test_req376_repos_for_every_repo_option(cws, path, option):
    assert tab(cws, f"orch {path} {option} ") == ["csaf-pipeline", "csaf-toolkit", "sys"]


def test_req376_check_names(cws, tmp_path):
    listed = orch("doctor", "--list", cwd=tmp_path).stdout.splitlines()
    names = tab(cws, "orch doctor --only ")
    assert names
    assert all(any(x.startswith(n) for x in listed) for n in names)
    assert len(names) == len([x for x in listed if not x.startswith("(")])


def test_req376_current_step(cws):
    toml = cws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f'\n[repos.{TOOLKIT}.pipeline]\nsteps = ["propose", "plan"]\npropose_role = "arch"\n'
        + f'\n[repos.{PIPELINE}.pipeline]\nsteps = ["propose", "plan", "work"]\npropose_role = "arch"\n',
        encoding="utf-8",
    )
    run = {"state": "waiting", "run": "r1", "index": 1}
    (cws.data / "state.json").write_text(
        json.dumps(
            {
                "pipeline": {
                    TOOLKIT: {**run, "steps": ["propose", "plan"]},
                    PIPELINE: {**run, "steps": ["propose", "plan", "work"], "index": 2},
                }
            }
        )
    )
    assert tab(cws, f"orch pipeline skip --repo {TOOLKIT} ") == ["plan"]
    assert tab(cws, f"orch pipeline skip --repo {PIPELINE} ") == ["work"]
    assert sorted(tab(cws, "orch pipeline skip ")) == ["plan", "work"]


def test_req376_roles_secrets_and_batches(cws):
    toml = cws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + '\n[notify]\nntfy_url = { secret = "ntfy-url" }\nntfy_token = { secret = "ntfy-token" }\n',
        encoding="utf-8",
    )
    (cws.data / "state.json").write_text(
        json.dumps(
            {"candidates": {"v": 1, "batches": [{"name": "alpha", "size": "S", "candidates": []}]}}
        )
    )
    roles = tab(cws, "orch prompts show ")
    assert {"arch", "review"} <= set(roles) and "ntfy-url" not in roles
    for line in ("secret set", "secret check", "secret rm"):
        assert tab(cws, f"orch {line} ") == ["ntfy-token", "ntfy-url"]
    assert tab(cws, "orch pipeline start ") == ["alpha"]


def test_req125_a_e_no_plugin_is_loaded_and_only_list_is_called(workspace, monkeypatch, tmp_path):
    marker = tmp_path / "marker"
    ws = workspace(plugin_files=["plugins/m.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "m.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    (ws.sys / ".orchestra").mkdir()
    for line in (
        "orch answer ",
        "orch approve ",
        "orch unpause ",
        "orch prompts --copy ",
        "orch plan --change ",
        "orch pause ",
        "orch queue --repo ",
        "orch gate run --backend ",
    ):
        tab(ws, line)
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
    assert tab(cws, "orch answer ") == ["q1"]
    write_cache(cws, ids=["bad\x1b[2J", "$(touch x)", "ok"])
    assert tab(cws, "orch approve ") == ["ok"]
    assert not (cws.sys / "x").exists() and not (tmp_path / "x").exists()


def test_req124_b_unsafe_values_are_dropped_and_nothing_is_created(cws, tmp_path):
    unsafe = ["$(touch x1)", "`touch x2`", "a;touch x3", "b c", "x{a,b}", "~root"]
    unsafe += ["-rf", "*", "[ab]", "a*"]
    put_questions(cws, *({"id": v} for v in unsafe), {"id": "app-1"})
    assert tab(cws, "orch answer ") == ["app-1"]
    write_cache(cws, ids=[*unsafe, "app-1"])
    assert tab(cws, "orch approve ") == ["app-1"]
    assert not [p for p in cws.sys.iterdir() if p.name.startswith("x")]
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("x")]


def test_unsafe_value_dropped_scenario(cws):
    put_questions(cws, {"id": "x{a,b}"}, {"id": "app-1"})
    assert tab(cws, "orch answer ") == ["app-1"]


def test_req125_c_every_failure_is_silent(cws):
    put_questions(cws, {"id": "q1"})
    (cws.data / "state.json").write_text("[")
    assert tab(cws, "orch unpause ") == []
    assert tab(cws, "orch approve ", env_extra={"FAKE_BD_FAIL": "list"}) == []
    (cws.sys / "orch.toml").write_text("[[[")
    for line in ("orch answer ", "orch approve ", "orch unpause ", "orch plan --change "):
        assert tab(cws, line) == []


def test_req125_d_missing_data_dir_stays_absent(cws):
    ids = ready(cws)
    cws.data.rmdir()
    assert tab(cws, "orch approve ") == ids
    assert not cws.data.exists()


def test_req125_d_preplanted_tmp_symlink_is_not_followed(cws, monkeypatch):
    ids = ready(cws)
    target = cws.root / "victim"
    target.write_text("keep")
    monkeypatch.setattr(os, "getpid", lambda: 4242)
    (cws.data / "completion-approve.json.4242.tmp").symlink_to(target)
    monkeypatch.chdir(cws.sys)
    assert list(cli_parser._complete_approve(parsed_args=None)) == ids
    assert target.read_text() == "keep"
    # the temp name is random now (mkstemp), so the preplanted name is never used
    assert cache_file(cws).is_file() and not cache_file(cws).is_symlink()


def test_req125_d_oversized_cache_is_ignored(cws):
    ids = ready(cws)
    body = {
        "v": 1,
        "config": str((cws.sys / "orch.toml").resolve()),
        "time": time.time(),
        "ids": ["old"],
        "pad": "p" * (5 << 20),
    }
    cache_file(cws).write_text(json.dumps(body))
    assert tab(cws, "orch approve ") == ids


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs POSIX FIFOs")
def test_req125_d_fifo_cache_is_ignored_without_blocking(cws):
    ids = ready(cws)
    os.mkfifo(cache_file(cws))
    assert tab(cws, "orch approve ") == ids


def test_req125_b_c1_control_values_are_dropped(cws):
    put_questions(cws, {"id": "a\x9bb"}, {"id": "\x85"}, {"id": "\x7f"}, {"id": "qé"}, {"id": "q2"})
    assert tab(cws, "orch answer ") == ["q2"]


def test_req125_b_unsafe_change_names_are_dropped(cws):
    base = cws.root / "csaf-toolkit" / "openspec" / "changes"
    for n in ("ok-1", "has space", "$(x)", "a..b", "archive", "-lead", "x" * 101):
        (base / n).mkdir(parents=True)
    assert tab(cws, "orch plan --change ") == ["ok-1"]


def test_req125_b_forged_cache_is_filtered_for_every_unsafe_value(cws):
    write_cache(cws, ids=["a\nb", "c\x9bd", "x" * 201, "", "ok", "y" * 200])
    assert tab(cws, "orch approve ") == ["ok", "y" * 200]


def test_req125_d_cache_within_ten_seconds_is_a_hit_and_older_is_a_miss(cws, monkeypatch):
    # In process with a pinned clock: process start-up delays cannot age the cache.
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    calls = []

    def fresh(db):
        calls.append(db)
        return [{"id": "new"}]

    monkeypatch.setattr("beads_orch.app.cli.parser.open_issues", fresh)
    monkeypatch.setattr("beads_orch.app.cli.parser.has_label", lambda db, x, label: True)
    monkeypatch.setattr("beads_orch.app.cli.parser.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.checks.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.show.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.pipeline.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.candidates.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.control.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.status.all_dbs", lambda: ["db"])
    monkeypatch.chdir(cws.sys)
    write_cache(cws, 2)
    assert list(cli_parser._complete_approve(parsed_args=None)) == ["old"]
    assert calls == []
    write_cache(cws, 11)
    assert list(cli_parser._complete_approve(parsed_args=None)) == ["new"]
    assert calls == ["db"]


def test_req125_d_cache_for_another_config_is_a_miss(cws):
    ids = ready(cws)
    write_cache(cws, 0, config=str(cws.sys / "other" / "orch.toml"))
    assert tab(cws, "orch approve ") == ids


def test_req125_d_cache_is_cut_to_1000_ids(cws, monkeypatch):
    many = [{"id": f"t{i}"} for i in range(1001)]
    monkeypatch.setattr("beads_orch.app.cli.parser.open_issues", lambda db: many)
    monkeypatch.setattr("beads_orch.app.cli.parser.has_label", lambda db, x, label: True)
    monkeypatch.setattr("beads_orch.app.cli.parser.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.checks.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.show.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.pipeline.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.candidates.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.control.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.status.all_dbs", lambda: ["db"])
    monkeypatch.chdir(cws.sys)
    out = list(cli_parser._complete_approve(parsed_args=None))
    assert out == [f"t{i}" for i in range(20)]
    assert len(json.loads(cache_file(cws).read_text())["ids"]) == 1000


def test_req125_d_symlinked_cache_name_is_replaced_not_written_through(cws):
    ids = ready(cws)
    victim = cws.root / "victim"
    victim.write_text("keep")
    cache_file(cws).symlink_to(victim)
    assert tab(cws, "orch approve ") == ids
    assert victim.read_text() == "keep"
    assert not cache_file(cws).is_symlink()
    assert json.loads(cache_file(cws).read_text())["ids"] == ids


def test_req125_d_data_dir_gains_no_other_file_than_the_cache(cws):
    ready(cws)
    before = {p.name for p in cws.data.iterdir()}
    for line in (
        "orch answer ",
        "orch unpause ",
        "orch plan --change ",
        "orch prompts --copy ",
        "orch approve ",
    ):
        tab(cws, line)
    assert {p.name for p in cws.data.iterdir()} - before == {"completion-approve.json"}


# ------------------------------------------------------------------ tickets per command (REQ-374)

TOOLKIT, PIPELINE = "csaf-toolkit", "csaf-pipeline"


def make(ws, repo, title, *labels, kind="task"):
    args = ["create", title, "-t", kind]
    if labels:
        args += ["-l", ",".join(labels)]
    return ws.bd(repo, *args)["id"]


def put_runs(ws, *runs):
    """runs: (ticket, repo, end) agent lines in the run journal."""
    lines = [
        {"v": 1, "type": "agent", "ticket": t, "repo": r, "start": e, "end": e} for t, r, e in runs
    ]
    (ws.data / "runs.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))


def test_req374_logs_offers_run_tickets_newest_first(cws):
    now = datetime.now(UTC)
    day = timedelta(days=1)
    put_runs(
        cws,
        ("app-1", TOOLKIT, (now - day).isoformat(timespec="seconds")),
        ("app-2", TOOLKIT, now.isoformat(timespec="seconds")),
    )
    make(cws, TOOLKIT, "never ran")
    assert tab(cws, "orch logs ") == ["app-2", "app-1"]
    assert bd_verbs(cws).count("list") == 1


def test_req375_logs_shows_ticket_title_in_zsh(cws):
    ticket = make(cws, TOOLKIT, "Recently closed ticket")
    cws.bd(TOOLKIT, "close", ticket)
    put_runs(cws, (ticket, TOOLKIT, datetime.now(UTC).isoformat(timespec="seconds")))
    cws.log.unlink(missing_ok=True)
    env = {"_ARGCOMPLETE_SUPPRESS_SPACE": "1"}
    got = tab(cws, "orch logs ", shell="zsh", env_extra=env)  # noqa: S604
    assert got == [f"{ticket}:Recently closed ticket"]
    calls = [json.loads(x)["argv"] for x in cws.log.read_text().splitlines()]
    assert calls == [["list", "--all", "--limit", "0"]]
    assert (cws.data / "completion-run-tickets.json").is_file()


def test_req375_logs_titles_follow_the_repo_across_cache_hits(cws):
    now = datetime.now(UTC).isoformat(timespec="seconds")
    a = make(cws, TOOLKIT, "Toolkit work")
    b = make(cws, PIPELINE, "Pipeline work")
    put_runs(cws, (a, TOOLKIT, now), (b, PIPELINE, now))
    env = {"_ARGCOMPLETE_SUPPRESS_SPACE": "1"}

    def zsh(line):
        return sorted(tab(cws, line, shell="zsh", env_extra=env))  # noqa: S604

    assert zsh(f"orch logs --repo {TOOLKIT} ") == [f"{a}:Toolkit work"]
    assert zsh(f"orch logs --repo {PIPELINE} ") == [f"{b}:Pipeline work"]
    assert zsh("orch logs ") == sorted([f"{a}:Toolkit work", f"{b}:Pipeline work"])
    assert zsh(f"orch logs --repo {TOOLKIT} ") == [f"{a}:Toolkit work"]


def test_req375_title_next_to_the_id(cws):
    t = make(cws, TOOLKIT, "Fix the login", "role:worker")
    line, env = "orch prompts show --ticket ", {"_ARGCOMPLETE_SUPPRESS_SPACE": "1"}
    got = tab(cws, line, shell="zsh", env_extra=env)  # noqa: S604
    assert got == [f"{t}:Fix the login"]


def test_req375_bash_gets_ids_only(cws):
    t = make(cws, TOOLKIT, "Fix the login", "role:worker")
    assert tab(cws, "orch prompts show --ticket ", shell="bash") == [t]  # noqa: S604


def test_req374_bound(cws):
    for n in range(30):
        make(cws, TOOLKIT, f"T{n}", "role:worker")
    assert len(tab(cws, "orch prompts show --ticket ")) == 20


def test_req374_ticket_without_a_role(cws):
    with_role = make(cws, TOOLKIT, "has", "role:worker")
    make(cws, TOOLKIT, "bare")
    assert tab(cws, "orch prompts show --ticket ") == [with_role]


def test_req374_repo_narrows_the_tickets(cws):
    make(cws, TOOLKIT, "toolkit root")
    lib = make(cws, PIPELINE, "pipeline root")
    assert tab(cws, f"orch expedite --repo {PIPELINE} ") == [lib]


def test_req374_one_bd_list_per_repo(cws):
    make(cws, TOOLKIT, "root", "role:worker")
    cws.log.unlink(missing_ok=True)
    first = tab(cws, "orch expedite ")
    assert tab(cws, "orch expedite ") == first
    calls = [json.loads(x) for x in cws.log.read_text().splitlines()]
    assert {c["argv"][0] for c in calls} == {"list"}
    dirs = [c["beads_dir"] for c in calls]
    assert len(dirs) == len(set(dirs)) == len(cli_repos(cws))


def cli_repos(ws):
    return ["sys", TOOLKIT, PIPELINE]


def test_req374_unexpedite_offers_expedited(cws):
    marks = [
        {"db": TOOLKIT, "kind": "ticket", "id": "x-1", "since": "2026-01-01T00:00:00+00:00"},
        {"db": TOOLKIT, "kind": "change", "id": "chg", "since": "2026-01-02T00:00:00+00:00"},
        {"db": PIPELINE, "kind": "ticket", "id": "x-2", "since": "2026-01-03T00:00:00+00:00"},
    ]
    (cws.data / "state.json").write_text(json.dumps({"expedited": marks}))
    assert tab(cws, "orch unexpedite ") == ["x-2", "x-1"]
    assert tab(cws, f"orch unexpedite --repo {TOOLKIT} ") == ["x-1"]


def test_req374_candidates_and_decision_records(cws):
    cand = make(cws, TOOLKIT, "cand", "openspec-candidate")
    make(cws, TOOLKIT, "work", "role:worker")
    dec = make(cws, TOOLKIT, "dec", "decision", kind="decision")
    reg = make(cws, TOOLKIT, "registered", "decision", kind="decision")
    entry = {"sha": "a" * 64, "date": "2026-01-01", "areas": [], "scope": "base", "source": "t"}
    (cws.data / "state.json").write_text(json.dumps({"decisions": {TOOLKIT: {reg: entry}}}))
    assert tab(cws, "orch candidates pin ") == [cand]
    assert tab(cws, f"orch decisions accept --repo {TOOLKIT} ") == [dec]


def put_ranking(ws, names=("alpha", "beta"), shown=True):
    """A stored ranking with one batch per name, each holding one open candidate. Unless `shown`
    is False, the table was displayed in the order of `names`, so `accept` numbers it so."""
    rows = [
        {
            "name": name,
            "candidates": [make(ws, TOOLKIT, f"cand {name}", "openspec-candidate")],
            "size": "S",
            "blocked_by": [],
            "reason": f"because {name}",
        }
        for name in names
    ]
    ticket = make(ws, TOOLKIT, "rank", "role:rank")
    ranking = {
        "v": 1,
        "at": "2026-11-03T10:00:00Z",
        "db": TOOLKIT,
        "ticket": ticket,
        "batches": rows,
        "housekeeping": [],
        "where": {c: TOOLKIT for b in rows for c in b["candidates"]},
    }
    if shown:
        keys = [f"batch:{name}" for name in names]
        ranking["shown"] = {"ticket": ticket, "at": ranking["at"], "keys": keys}
    (ws.data / "state.json").write_text(json.dumps({"candidates": ranking}))


RANK_ROLE = '\n[roles.rank]\nlevel = "system"\nkind = "rank"\ntool = "fake"\nprompt = "ranker.md"\n'


def set_autonomy(ws, autonomy):
    """Enable the [candidates] table with a rank role, as `accept` needs (ADR-0025)."""
    toml = ws.sys / "orch.toml"
    toml.write_text(toml.read_text() + RANK_ROLE + f"\n[candidates]\nautonomy = {autonomy}\n")


def test_accept_offers_row_numbers_and_all_with_descriptions(cws):
    put_ranking(cws)
    set_autonomy(cws, 1)
    before = (cws.data / "state.json").read_bytes()
    assert tab(cws, "orch candidates accept ") == ["1", "2", "all"]
    zsh = {"_ARGCOMPLETE_SUPPRESS_SPACE": "1"}
    assert tab(cws, "orch candidates accept ", shell="zsh", env_extra=zsh) == [  # noqa: S604
        "1:batch alpha",
        "2:batch beta",
        "all:every row shown",
    ]
    assert tab(cws, "orch candidates accept 1 ") == ["2"]  # typed numbers are not offered again
    assert tab(cws, "orch candidates accept 01 ") == ["2"]  # 01 is row 1 to accept
    assert tab(cws, "orch candidates accept all ") == []  # all takes no other word
    assert (cws.data / "state.json").read_bytes() == before  # no state written


def test_accept_offers_the_shown_table_order_not_the_live_one(cws):
    put_ranking(cws, names=("beta", "alpha"))  # the table shown ranks beta first
    set_autonomy(cws, 1)
    rows = json.loads((cws.data / "state.json").read_text())
    rows["candidates"]["batches"].reverse()  # the live ranking now lists alpha first
    (cws.data / "state.json").write_text(json.dumps(rows))
    zsh = {"_ARGCOMPLETE_SUPPRESS_SPACE": "1"}
    assert tab(cws, "orch candidates accept ", shell="zsh", env_extra=zsh) == [  # noqa: S604
        "1:batch beta",
        "2:batch alpha",
        "all:every row shown",
    ]


def test_accept_offers_all_for_a_shown_empty_ranking(cws):
    put_ranking(cws, names=())
    set_autonomy(cws, 1)
    assert tab(cws, "orch candidates accept ") == ["all"]


@pytest.mark.parametrize(
    "case",
    ["no ranking", "autonomy 0", "table never shown", "table from an older ranking"],
)
def test_accept_offers_nothing_without_a_shown_ranking_or_at_autonomy_0(cws, case):
    put_ranking(cws, shown=case != "table never shown")
    set_autonomy(cws, 0 if case == "autonomy 0" else 1)
    if case == "no ranking":
        (cws.data / "state.json").write_text(json.dumps({"candidates": {"v": 1}}))
    if case == "table from an older ranking":
        state = json.loads((cws.data / "state.json").read_text())
        state["candidates"]["shown"]["at"] = "2026-11-02T10:00:00Z"
        (cws.data / "state.json").write_text(json.dumps(state))
    assert tab(cws, "orch candidates accept ") == []


def seeded(ws):
    a = make(ws, TOOLKIT, "A", "role:worker")
    c = make(ws, TOOLKIT, "C", "openspec-candidate")
    d = make(ws, TOOLKIT, "D", "decision", kind="decision")
    return {
        "prompt-tickets": ("orch prompts show --ticket ", [a]),
        "expedite-tickets": ("orch expedite ", sorted([a, c, d])),
        "candidates": ("orch candidates pin ", [c]),
        "decisions": (f"orch decisions accept --repo {TOOLKIT} ", [d]),
    }


KINDS = ["prompt-tickets", "expedite-tickets", "candidates", "decisions"]


@pytest.mark.parametrize("kind", KINDS)
def test_req125_d_new_cache_files_are_hardened(cws, kind):
    line, ids = seeded(cws)[kind]
    path = cws.data / f"completion-{kind}.json"
    assert tab(cws, line) == ids
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    repo = TOOLKIT if "--repo" in line else None
    good = {"v": 1, "config": str((cws.sys / "orch.toml").resolve()), "repo": repo}
    forged = good | {"time": time.time(), "ids": ["old"]}
    path.write_text(json.dumps(forged))
    assert tab(cws, line) == ["old"]  # a fresh cache is used
    path.write_text(json.dumps(forged | {"config": "/else"}))
    assert tab(cws, line) == ids  # per config
    path.write_text(json.dumps(forged | {"pad": "p" * (5 << 20)}))
    assert tab(cws, line) == ids  # oversized
    path.unlink()
    victim = cws.root / "victim"
    victim.write_text("keep")
    path.symlink_to(victim)
    assert tab(cws, line) == ids  # symlink replaced, not written through
    assert victim.read_text() == "keep" and not path.is_symlink()
    path.unlink()
    if hasattr(os, "mkfifo"):
        os.mkfifo(path)
        assert tab(cws, line) == ids  # FIFO ignored without blocking
        path.unlink()
    cws.data.rmdir() if not list(cws.data.iterdir()) else shutil.rmtree(cws.data)
    assert tab(cws, line) == ids
    assert not cws.data.exists()  # missing data directory stays absent


@pytest.mark.parametrize("content", ["[", "{}", "null", "\x00\x01", '{"ids": '])
def test_req125_c_corrupt_state_and_question_files_are_silent(cws, content):
    (cws.data / "state.json").write_text(content)
    qdir = cws.data / "questions"
    qdir.mkdir()
    (qdir / "bad.json").write_text(content)
    for line in (
        "orch answer ",
        "orch unpause ",
        "orch plan --change ",
        "orch approve ",
        "orch prompts --copy ",
    ):
        tab(cws, line)


def test_req190_c_providers_come_from_the_configuration_only(cws, tmp_path):
    config = (cws.sys / "orch.toml").read_text(encoding="utf-8")
    config = config.replace(
        "[tools.fake]\ncmd =", '[tools.fake]\nprovider = "zeta\\u001b[2J"\ncmd ='
    )
    config = config.replace("[tools.qwen]\ncmd =", '[tools.qwen]\nprovider = "alpha"\ncmd =')
    (cws.sys / "orch.toml").write_text(config, encoding="utf-8")
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    (cws.data / "state.json").write_text(
        json.dumps(
            {
                "paused": {"ghost": {"until": until}},
                "dispatch_pause": {"by": "x", "since": "x", "until": None, "reason": "r"},
            }
        )
    )
    cws.log.write_text("")
    assert tab(cws, "orch pause ") == ["alpha"]
    (cws.data / "state.json").write_text("{not json")
    assert tab(cws, "orch pause ") == ["alpha"]
    assert bd_verbs(cws) == []


def test_providers_for_pause_scenario(cws):
    config = (cws.sys / "orch.toml").read_text(encoding="utf-8")
    config = config.replace("[tools.fake]\ncmd =", '[tools.fake]\nprovider = "zeta"\ncmd =')
    config = config.replace("[tools.qwen]\ncmd =", '[tools.qwen]\nprovider = "alpha"\ncmd =')
    (cws.sys / "orch.toml").write_text(config, encoding="utf-8")
    assert tab(cws, "orch pause ") == ["alpha", "zeta"]


# ------------------------------------------------------------------ bash-completion loader (ADR-0068)

# ------------------------------------------------------------------ bash-completion loader (ADR-0068)

REPO_ROOT = Path(__file__).resolve().parents[2]
LOADER = REPO_ROOT / "completions" / "bash" / "orch"
BASH_COMPLETION = Path("/usr/share/bash-completion/bash_completion")


def write_stand_in(bin_dir: Path) -> Path:
    """A `bin_dir/orch` that runs this checkout's orch."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    stand_in = bin_dir / "orch"
    stand_in.write_text(
        "#!/bin/sh\n"
        f"PYTHONPATH={REPO_ROOT / 'src'} exec {sys.executable} "
        '-c "import sys; from beads_orch.app.cli.main import main; sys.exit(main())" "$@"\n',
        encoding="utf-8",
    )
    stand_in.chmod(0o755)
    return stand_in


def _bash_dirs() -> str:
    return os.pathsep.join(sorted({str(Path(BASH).parent), "/usr/bin", "/bin"}))  # type: ignore[arg-type]


@needs_bash
def test_req354_loader_same_as_manual(tmp_path):
    write_stand_in(tmp_path / "bin")
    path = {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    manual = run_bash("source <(orch completion bash); complete -p orch", tmp_path, path)
    loaded = run_bash(f"set -- orch; . {LOADER}; complete -p orch", tmp_path, path)
    assert manual.returncode == 0, manual.stderr
    assert loaded.returncode == 0, loaded.stderr
    assert loaded.stdout == manual.stdout != ""
    assert loaded.stderr == ""
    r = run_bash(
        f"set -- orch; . {LOADER}; COMP_LINE='orch ap'; COMP_POINT=7; "
        "COMP_WORDS=(orch ap); COMP_CWORD=1; "
        "_python_argcomplete_orch orch ap orch; "
        "printf '%s\\n' \"${COMPREPLY[@]}\"",
        tmp_path,
        path,
    )
    assert r.stdout.split() == ["approve"]


@needs_bash
def test_req354_typed_path_not_run(tmp_path):
    stand_in = write_stand_in(tmp_path / "bin")
    ran = tmp_path / "path-orch-ran"
    real = stand_in.read_text(encoding="utf-8").replace("\n", f"\ntouch {ran}\n", 1)
    stand_in.write_text(real, encoding="utf-8")
    typed = tmp_path / "orch"
    typed.write_text(f"#!/bin/sh\ntouch {tmp_path / 'marker'}\n", encoding="utf-8")
    typed.chmod(0o755)
    path = {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    r = run_bash(
        f"set -- ./orch; . {LOADER}; COMP_LINE='./orch ap'; COMP_POINT=9; "
        "COMP_WORDS=(./orch ap); COMP_CWORD=1; COMPREPLY=(); "
        "_python_argcomplete_orch ./orch ap ./orch; "
        "printf '%s\\n' \"${COMPREPLY[@]}\"",
        tmp_path,
        path,
    )
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "marker").exists()
    assert ran.exists()


@needs_bash
@pytest.mark.parametrize("mode", ["missing", "failing", "without_extra"])
def test_req354_missing_or_failing_orch(tmp_path, mode):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if mode != "missing":
        body = {
            "failing": "echo boom >&2\nexit 2\n",
            "without_extra": f"echo '{cli.COMPLETION_HINT}' >&2\nexit 1\n",
        }[mode]
        failing = bin_dir / "orch"
        failing.write_text(f"#!/bin/sh\n{body}", encoding="utf-8")
        failing.chmod(0o755)
    path = {"PATH": f"{bin_dir}{os.pathsep}{_bash_dirs()}"}
    r = run_bash(f"set -- orch; . {LOADER}", tmp_path, path)
    assert r.stdout == "" and r.stderr == ""
    r = run_bash(
        f"set -- orch; . {LOADER}; COMP_LINE='orch ap'; COMP_POINT=7; "
        "COMP_WORDS=(orch ap); COMP_CWORD=1; COMPREPLY=(); "
        "_python_argcomplete_orch orch ap orch; "
        'echo "${#COMPREPLY[@]}"',
        tmp_path,
        path,
    )
    assert r.stdout == "0\n" and r.stderr == ""


@needs_bash
@pytest.mark.skipif(not BASH_COMPLETION.exists(), reason="bash-completion not installed")
def test_req353_found_by_bash_completion(tmp_path):
    venv = tmp_path / "venv"
    stand_in = write_stand_in(venv / "bin")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "orch").symlink_to(stand_in)
    loader_dir = venv / "share" / "bash-completion" / "completions"
    loader_dir.mkdir(parents=True)
    shutil.copy(LOADER, loader_dir / "orch")
    env = {
        "PATH": f"{tmp_path / 'bin'}{os.pathsep}{_bash_dirs()}",
        "XDG_DATA_DIRS": str(tmp_path / "xdg"),
    }
    script = (
        f". {BASH_COMPLETION}; "
        "if declare -F _comp_load >/dev/null; then _comp_load orch; "
        "else __load_completion orch; fi; "
        "COMP_LINE='orch ap'; COMP_POINT=7; COMP_WORDS=(orch ap); COMP_CWORD=1; "
        "_python_argcomplete_orch orch ap orch; "
        "printf '%s\\n' \"${COMPREPLY[@]}\""
    )
    r = run_bash(script, tmp_path, env)
    assert r.stdout.split() == ["approve"], r.stderr


@pytest.mark.skipif(shutil.which("zsh") is None, reason="zsh not available")
def test_req354_zsh_loader_offers_titles(tmp_path):
    write_stand_in(tmp_path / "bin")
    loader_dir = tmp_path / "site-functions"
    loader_dir.mkdir()
    shutil.copy(REPO_ROOT / "completions" / "zsh" / "_orch", loader_dir / "_orch")
    env = {
        "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
    }
    script = (
        f"fpath=({loader_dir} $fpath); autoload -Uz compinit; compinit -u -d {tmp_path}/zcompdump; "
        "print -r -- ${_comps[orch]}"
    )
    r = subprocess.run(
        [shutil.which("zsh"), "-f", "-c", script],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
        timeout=60,
    )
    assert r.stdout.strip() == "_orch", r.stderr
    assert r.stderr == ""


def test_req375_title_of_control_characters_only_offers_the_id_alone(cws):
    t = make(cws, TOOLKIT, "\x1b[2J\t\x07", "role:worker")
    env = {"_ARGCOMPLETE_SUPPRESS_SPACE": "1"}
    got = tab(cws, "orch prompts show --ticket ", shell="zsh", env_extra=env)  # noqa: S604
    assert got in ([t], [f"{t}:"])  # the id, with an empty description for zsh


def test_req374_unconfigured_repo_does_not_narrow_and_is_silent(cws):
    first = make(cws, TOOLKIT, "toolkit root")
    second = make(cws, PIPELINE, "pipeline root")
    got = tab(cws, "orch expedite --repo nope ")  # asserts empty stderr and exit 0
    assert set(got) <= {first, second}


@pytest.mark.parametrize("line", ["orch expedite ", "orch prompts show --ticket ", "orch logs "])
def test_req125_c_ticket_completion_with_broken_config_is_silent(cws, line):
    make(cws, TOOLKIT, "root", "role:worker")
    (cws.sys / "orch.toml").write_text("[[[")
    assert tab(cws, line) == []
