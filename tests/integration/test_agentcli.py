"""Offline coverage for the ADR-0007 agent callback command."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch.app.cli import agent as agentcli
from tests.conftest import PROC_DEADLINE

pytestmark = pytest.mark.component("runner")

SRC = str(Path(__file__).resolve().parents[2] / "src")


def run_agentcli(cwd, *args, data=b"", config="unused.toml", db="csaf-toolkit", extra_env=None):
    env = os.environ | {"PYTHONPATH": SRC, "ORCH_DB": db}
    env.pop("ORCH_RESULT_FILE", None)
    env.update(extra_env or {})
    if config is None:
        env.pop("ORCH_AGENT_CONFIG", None)
    else:
        env["ORCH_AGENT_CONFIG"] = str(config)
    return subprocess.run(
        [sys.executable, "-m", "beads_orch.app.cli.agent", *args],
        cwd=cwd,
        env=env,
        input=data,
        capture_output=True,
    )


def test_question_and_backlog_use_run_db(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    config = ws.sys / "orch.toml"
    monkeypatch.setenv("ORCH_CONFIG", str(tmp_path / "missing.toml"))
    r = run_agentcli(
        tmp_path,
        "ask",
        "--blocks",
        tid,
        "--question",
        "Worker asks a question",
        "--context",
        "Some context",
        "--option",
        "A=First",
        "--suggest",
        "A",
        config=config,
    )
    assert r.returncode == 0, r.stderr
    issues = ws.issues("csaf-toolkit")
    qid = next(i for i, x in issues.items() if "question" in x["labels"])
    assert issues[qid]["title"] == "Question: Worker asks a question"
    assert qid in issues[tid]["deps"]
    assert ws.issues("sys") == {}
    subdir = ws.root / "csaf-toolkit" / "tests"
    subdir.mkdir()
    args = ("backlog", "--from", tid, "--title", "One finding", "--details", "Details")
    first = run_agentcli(subdir, *args, config=config)
    second = run_agentcli(tmp_path, *args, config=config)
    assert first.returncode == second.returncode == 0
    assert first.stdout == second.stdout
    findings = [x for x in ws.issues("csaf-toolkit").values() if "backlog" in x["labels"]]
    assert len(findings) == 1
    assert findings[0]["links"] == [[tid, "discovered-from"]]
    assert ws.issues("sys") == {}


@pytest.mark.parametrize("config", [None, ""])
@pytest.mark.parametrize(
    "args",
    [
        ("ask", "--blocks", "task", "--question", "Question"),
        ("backlog", "--title", "Finding"),
        ("ids", "ADR-"),
        ("result", "--status", "done"),
    ],
)
def test_outside_run_has_no_effects(workspace, tmp_path, config, args):
    ws = workspace()
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    r = run_agentcli(cwd, *args, config=config)
    assert r.returncode == 2
    assert r.stderr.decode().strip() == agentcli.OUTSIDE_RUN
    assert all(ws.issues(repo) == {} for repo in ("sys", "csaf-toolkit", "csaf-pipeline"))
    assert not (cwd / ".orch-result.json").exists()
    assert r.stdout == b""
    assert not (ws.sys / ".orchestra" / "state.json").exists()
    assert not (ws.sys / ".orchestra" / "state.lock").exists()
    assert list(cwd.iterdir()) == []


@pytest.mark.parametrize("config", [None, "unused"])
def test_unknown_subcommand(tmp_path, config):
    r = run_agentcli(tmp_path, "run", config=config)
    assert r.returncode == 2
    assert "invalid choice" in r.stderr.decode()
    assert all(sub in r.stderr.decode() for sub in agentcli.SUBCOMMANDS)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("summary", ["Added the parser and two tests", "tab\tcontrol\x1f", ""])
def test_result_options(tmp_path, summary):
    r = run_agentcli(tmp_path, "result", "--status", "done", "--summary", summary)
    assert r.returncode == 0, r.stderr
    target = tmp_path / ".orch-result.json"
    assert json.loads(target.read_bytes()) == {"status": "done", "summary": summary}
    assert r.stdout.decode().strip() == f"result written to {target}"


def test_result_options_override_stdin(tmp_path):
    r = run_agentcli(tmp_path, "result", "--status", "", data=b"not JSON")
    assert r.returncode == 0
    assert json.loads((tmp_path / ".orch-result.json").read_bytes()) == {"status": ""}


@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"])
def test_stdin_fields_unicode_and_replay(tmp_path, bom):
    obj = {"status": "approved", "findings": [], "notes": "ok é"}
    data = bom + json.dumps(obj, ensure_ascii=False).encode()
    target = tmp_path / ".orch-result.json"
    for _ in range(2):
        r = run_agentcli(tmp_path, "result", data=data)
        assert r.returncode == 0, r.stderr
        assert target.read_text() == json.dumps(obj, ensure_ascii=False)
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize(
    "data,problem",
    [
        (b'{"status":"done","summary":"raw\x00nul"}', "Invalid control character at"),
        (b'{"summary":"done"}', '"status" is required'),
        (b"[1]", "stdin must be a JSON object, got array"),
        (b'"text"', "stdin must be a JSON object, got string"),
        (b"1", "stdin must be a JSON object, got number"),
        (b"1.5", "stdin must be a JSON object, got number"),
        (b"true", "stdin must be a JSON object, got boolean"),
        (b"null", "stdin must be a JSON object, got null"),
        (b'{"status":1}', '"status" must be a string'),
        (b"\xff", "stdin is not valid UTF-8 (byte 0)"),
        (b"", "stdin is empty; expected a JSON object or --status"),
        (b" \r\n\t", "stdin is empty; expected a JSON object or --status"),
    ],
)
@pytest.mark.parametrize("existing", [False, True])
def test_invalid_stdin_preserves_result(tmp_path, data, problem, existing):
    target = tmp_path / ".orch-result.json"
    if existing:
        target.write_bytes(b"previous result\n")
    r = run_agentcli(tmp_path, "result", data=data)
    assert r.returncode == 2
    error = r.stderr.decode().strip()
    assert error.startswith("orch-agent result: ")
    assert problem in error
    assert len(r.stderr.decode().splitlines()) == 1
    if b"\x00" in data:
        assert "line 1 column 32" in error
        assert "raw\\x00nul" in error
    if existing:
        assert target.read_bytes() == b"previous result\n"
    else:
        assert not target.exists()
    assert not list(tmp_path.glob("*.tmp"))


def test_summary_requires_status(tmp_path):
    r = run_agentcli(tmp_path, "result", "--summary", "done", data=b'{"status":"done"}')
    assert r.returncode == 2
    assert r.stderr.decode().strip() == (
        "orch-agent result: --summary needs --status, or pipe a JSON object on stdin"
    )
    assert not (tmp_path / ".orch-result.json").exists()


def test_result_at_git_top_level(workspace):
    ws = workspace()
    repo = ws.root / "csaf-toolkit"
    subdir = repo / "src" / "x"
    subdir.mkdir(parents=True)
    r = run_agentcli(subdir, "result", "--status", "done")
    assert r.returncode == 0
    assert json.loads((repo / ".orch-result.json").read_bytes()) == {"status": "done"}
    assert not (subdir / ".orch-result.json").exists()


def test_result_replaces_symlink(tmp_path):
    linked = tmp_path / "t"
    linked.write_bytes(b"unchanged")
    target = tmp_path / ".orch-result.json"
    target.symlink_to(linked)
    r = run_agentcli(tmp_path, "result", "--status", "done")
    assert r.returncode == 0
    assert not target.is_symlink()
    assert json.loads(target.read_bytes()) == {"status": "done"}
    assert linked.read_bytes() == b"unchanged"


@pytest.mark.parametrize(
    "rel",
    [
        "rel/.orch-result.json",
        "result.json",
        ".orch-result.json.bak",
        "missing/.orch-result.json",
        "file-not-dir/.orch-result.json",
    ],
)
def test_result_file_rejected(tmp_path, rel):
    (tmp_path / "file-not-dir").write_bytes(b"x")
    existing = tmp_path / ".orch-result.json"
    existing.write_bytes(b"previous\n")
    value = rel if rel.startswith("rel/") else str(tmp_path / rel)
    before = set(tmp_path.iterdir())
    r = run_agentcli(tmp_path, "result", "--status", "done", extra_env={"ORCH_RESULT_FILE": value})
    assert r.returncode == 2
    err = r.stderr.decode()
    assert "ORCH_RESULT_FILE" in err
    assert value not in err
    assert existing.read_bytes() == b"previous\n"
    assert set(tmp_path.iterdir()) == before


def test_result_file_valid_from_other_cwd(workspace, tmp_path):
    ws = workspace()
    repo = ws.root / "csaf-toolkit"
    target = tmp_path / ".orch-result.json"
    r = run_agentcli(
        repo, "result", "--status", "done", extra_env={"ORCH_RESULT_FILE": str(target)}
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(target.read_bytes()) == {"status": "done"}
    assert not (repo / ".orch-result.json").exists()


@pytest.mark.parametrize("value", [None, ""])
def test_result_file_unset_or_empty_uses_git_top_level(workspace, value):
    ws = workspace()
    repo = ws.root / "csaf-toolkit"
    subdir = repo / "src" / "x"
    subdir.mkdir(parents=True)
    extra = None if value is None else {"ORCH_RESULT_FILE": value}
    r = run_agentcli(subdir, "result", "--status", "done", extra_env=extra)
    assert r.returncode == 0, r.stderr
    assert json.loads((repo / ".orch-result.json").read_bytes()) == {"status": "done"}


def test_result_file_symlink_replaced(tmp_path):
    linked = tmp_path / "t"
    linked.write_bytes(b"unchanged")
    target = tmp_path / ".orch-result.json"
    target.symlink_to(linked)
    r = run_agentcli(
        tmp_path, "result", "--status", "done", extra_env={"ORCH_RESULT_FILE": str(target)}
    )
    assert r.returncode == 0, r.stderr
    assert not target.is_symlink()
    assert json.loads(target.read_bytes()) == {"status": "done"}
    assert linked.read_bytes() == b"unchanged"


# ---- ADR-0008: free text on stdin -------------------------------------------------------------


def stdin_env(ws, tmp_path, monkeypatch):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    return ws.sys / "orch.toml", log, ws.sys / ".orchestra" / "questions"


def creates(log):
    if not log.exists():
        return []
    calls = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return [c for c in calls if c[0] == "create"]


def test_ask_stdin_values_pass_unchanged(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    config, log, qdir = stdin_env(ws, tmp_path, monkeypatch)
    log.unlink(missing_ok=True)
    obj = {
        "question": 'q "&calc&" %PATH%',
        "context": "c",
        "option": ["A=x", "B=y"],
        "suggest": "A",
    }
    data = json.dumps(obj).encode()
    r = run_agentcli(
        tmp_path, "ask", "--blocks", tid, "--answerer", "opus", data=data, config=config
    )
    assert r.returncode == 0, r.stderr
    (rec,) = [json.loads(f.read_text(encoding="utf-8")) for f in qdir.glob("*.json")]
    assert (rec["question"], rec["context"], rec["suggest"]) == (obj["question"], "c", "A")
    assert rec["options"] == {"A": "x", "B": "y"}
    assert [c[1] for c in creates(log)] == ["Question: " + obj["question"][:60]]


def test_backlog_stdin_and_argument_forms_share_finding(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    config, _, _ = stdin_env(ws, tmp_path, monkeypatch)
    data = b'{"title": "t", "details": "d"}'
    first = run_agentcli(tmp_path, "backlog", "--from", tid, data=data, config=config)
    second = run_agentcli(
        tmp_path, "backlog", "--from", tid, "--title", "t", "--details", "d", config=config
    )
    assert first.returncode == second.returncode == 0, first.stderr + second.stderr
    findings = [x for x in ws.issues("csaf-toolkit").values() if "backlog" in x["labels"]]
    assert len(findings) == 1


ASK_ERRORS = [
    (b"", "stdin is empty; expected a JSON object or --question"),
    (b" \n\t", "stdin is empty; expected a JSON object or --question"),
    (b"\xff", "stdin is not valid UTF-8 (byte 0)"),
    (b"{nope", "stdin is not valid JSON: "),
    (b"[1]", "stdin must be a JSON object, got array"),
    (b'"q"', "stdin must be a JSON object, got string"),
    (b'{"question": "q", "blocks": "X"}', "unknown key(s) on stdin: 'blocks'; allowed: question,"),
    (b'{"question": 1}', '"question" must be a string'),
    (b'{"question": null}', '"question" must be a string'),
    (b'{"question": " "}', 'stdin needs a non-empty "question"'),
    (b"{}", 'stdin needs a non-empty "question"'),
    (b'{"question": "q", "context": null}', '"context" must be a string'),
    (b'{"question": "q", "option": "A=x"}', '"option" must be an array of strings'),
    (b'{"question": "q", "option": [1]}', '"option" must be an array of strings'),
    (b'{"question": "q", "option": ["A=x", "Ax"]}', '"option" element 2 must look like "K=text"'),
    (b'{"question": "a\\u0000b"}', '"question" contains a character that cannot be passed on'),
    (b'{"question": "\\ud800"}', '"question" contains a character that cannot be passed on'),
    (
        b'{"question": "q", "option": ["A=\\u0000"]}',
        '"option" contains a character that cannot be passed on',
    ),
]


@pytest.mark.parametrize(("data", "problem"), ASK_ERRORS)
def test_ask_stdin_errors(workspace, tmp_path, monkeypatch, data, problem):
    ws = workspace()
    config, log, qdir = stdin_env(ws, tmp_path, monkeypatch)
    r = run_agentcli(tmp_path, "ask", "--blocks", "x", data=data, config=config)
    err = r.stderr.decode()
    assert r.returncode == 2
    assert len(err.splitlines()) == 1
    assert err.startswith("orch-agent ask: ")
    assert problem in err
    assert creates(log) == []
    assert not qdir.exists()


def test_stdin_with_free_text_option_is_refused(workspace, tmp_path, monkeypatch):
    ws = workspace()
    config, log, qdir = stdin_env(ws, tmp_path, monkeypatch)
    r = run_agentcli(
        tmp_path,
        "ask",
        "--blocks",
        "x",
        "--context",
        "c",
        "--option",
        "A=x",
        data=b'{"question": "q"}',
        config=config,
    )
    assert r.returncode == 2
    assert r.stderr.decode().strip() == (
        "orch-agent ask: free text must come either from stdin or from options, not both: "
        "--context, --option"
    )
    assert creates(log) == [] and not qdir.exists()


BACKLOG_ERRORS = [
    (b"", "stdin is empty; expected a JSON object or --title"),
    (b'{"title": 1}', '"title" must be a string'),
    (b'{"title": "t", "type": "bug"}', "unknown key(s) on stdin: 'type'; allowed: title, details"),
    (b'{"title": "t", "details": 1}', '"details" must be a string'),
    (b'{"title": ""}', 'stdin needs a non-empty "title"'),
]


@pytest.mark.parametrize(("data", "problem"), BACKLOG_ERRORS)
def test_backlog_stdin_errors(workspace, tmp_path, monkeypatch, data, problem):
    ws = workspace()
    config, log, _ = stdin_env(ws, tmp_path, monkeypatch)
    r = run_agentcli(tmp_path, "backlog", data=data, config=config)
    err = r.stderr.decode()
    assert r.returncode == 2
    assert len(err.splitlines()) == 1
    assert err.startswith("orch-agent backlog: ")
    assert problem in err
    assert creates(log) == []


def test_backlog_stdin_with_details_option_is_refused(workspace, tmp_path, monkeypatch):
    ws = workspace()
    config, log, _ = stdin_env(ws, tmp_path, monkeypatch)
    r = run_agentcli(tmp_path, "backlog", "--details", "d", data=b'{"title": "t"}', config=config)
    assert r.returncode == 2
    assert r.stderr.decode().strip().endswith("not both: --details")
    assert creates(log) == []


def test_argument_form_never_reads_stdin(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    config = ws.sys / "orch.toml"
    env = os.environ | {
        "PYTHONPATH": SRC,
        "ORCH_DB": "csaf-toolkit",
        "ORCH_AGENT_CONFIG": str(config),
    }
    p = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "beads_orch.app.cli.agent",
            "ask",
            "--blocks",
            tid,
            "--question",
            "q",
        ],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert p.wait(timeout=PROC_DEADLINE) == 0
    finally:
        p.kill()
        for f in (p.stdin, p.stdout, p.stderr):
            f.close()
    assert any("question" in x["labels"] for x in ws.issues("csaf-toolkit").values())


def test_stdin_bom_is_accepted(workspace, tmp_path, monkeypatch):
    ws = workspace()
    config, _, _ = stdin_env(ws, tmp_path, monkeypatch)
    r = run_agentcli(tmp_path, "backlog", data=b'\xef\xbb\xbf{"title": "bom"}', config=config)
    assert r.returncode == 0, r.stderr
    assert any(x["title"] == "bom" for x in ws.issues("csaf-toolkit").values())


def test_replayed_ask_files_question_once(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    config, log, qdir = stdin_env(ws, tmp_path, monkeypatch)
    log.unlink(missing_ok=True)
    obj = {"question": "Which one?", "context": "c", "option": ["A=x", "B=y"], "suggest": "A"}
    args = ("ask", "--blocks", tid, "--answerer", "opus")
    first = run_agentcli(tmp_path, *args, data=json.dumps(obj).encode(), config=config)
    second = run_agentcli(tmp_path, *args, data=json.dumps(obj).encode(), config=config)
    argv = ["--question", "Which one?", "--context", "c", "--option", "A=x"]
    argv += ["--option", "B=y", "--suggest", "A"]
    third = run_agentcli(tmp_path, *args, *argv, config=config)
    assert first.returncode == second.returncode == third.returncode == 0
    assert first.stdout == second.stdout == third.stdout
    assert len(creates(log)) == 1
    assert len(list(qdir.glob("*.json"))) == 1
    other = dict(obj, suggest="B")
    run_agentcli(tmp_path, *args, data=json.dumps(other).encode(), config=config)
    assert len(creates(log)) == 2


def test_ask_cut_off_at_dep_add_leaves_an_answerable_question(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    config, log, qdir = stdin_env(ws, tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_BD_FAIL", "dep add")
    args = ("ask", "--blocks", tid, "--question", "Which one?", "--answerer", "human")
    r = run_agentcli(tmp_path, *args, config=config)
    assert r.returncode != 0
    files = list(qdir.glob("*.json"))
    assert len(files) == 1
    q = json.loads(files[0].read_text(encoding="utf-8"))
    assert q["blocks"] == tid and not q["answer"]
    assert q["id"] in ws.issues("csaf-toolkit")


def _cut_off_ask(ws, tmp_path, monkeypatch, fail, answerer):
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    config, _, qdir = stdin_env(ws, tmp_path, monkeypatch)
    args = ("ask", "--blocks", tid, "--question", "Which one?", "--answerer", answerer)
    monkeypatch.setenv("FAKE_BD_FAIL", fail)
    assert run_agentcli(tmp_path, *args, config=config).returncode != 0
    monkeypatch.delenv("FAKE_BD_FAIL")
    (path,) = qdir.glob("*.json")
    return tid, args, config, path


def test_replayed_cut_off_ask_adds_the_missing_link(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid, args, config, path = _cut_off_ask(ws, tmp_path, monkeypatch, "dep add", "human")
    q = json.loads(path.read_text(encoding="utf-8"))
    assert q["notify_deferred"] is True  # the loop releases the notification
    assert q["id"] not in ws.issues("csaf-toolkit")[tid]["deps"]
    r = run_agentcli(tmp_path, *args, config=config)
    assert r.returncode == 0, r.stderr
    assert q["id"] in ws.issues("csaf-toolkit")[tid]["deps"]
    assert len(list(path.parent.glob("*.json"))) == 1


def test_replayed_cut_off_system_ask_creates_the_mirror(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _, args, config, path = _cut_off_ask(ws, tmp_path, monkeypatch, "Question from", "system")
    assert json.loads(path.read_text(encoding="utf-8"))["mirror"] is None
    r = run_agentcli(tmp_path, *args, config=config)
    assert r.returncode == 0, r.stderr
    q = json.loads(path.read_text(encoding="utf-8"))
    mirror = ws.issues(q["mirror"]["db"])[q["mirror"]["id"]]
    assert "role:answer-system" in mirror["labels"]


def test_agent_reserves_ids(workspace):
    ws = workspace()
    repo = ws.root / "csaf-toolkit"
    subdir = repo / "tests"
    subdir.mkdir()
    state = ws.sys / ".orchestra" / "state.json"
    r = run_agentcli(
        subdir, "ids", "ADR-", config=ws.sys / "orch.toml", extra_env={"ORCH_TICKET": "csaf-1"}
    )
    assert r.returncode == 0, r.stderr
    lines = r.stdout.decode().splitlines()
    assert len(lines) == 1 and lines[0].startswith("ADR-")
    ids = json.loads(state.read_text())["ids"]
    assert ids[f"csaf-toolkit:{lines[0]}"]["ticket"] == "csaf-1"
    human = subprocess.run(
        [sys.executable, "-m", "beads_orch", "ids", "--repo", "csaf-toolkit", "ADR-"],
        cwd=ws.sys,
        env=os.environ | {"PYTHONPATH": SRC},
        capture_output=True,
        text=True,
    )
    assert human.returncode == 0, human.stderr
    assert human.stdout.strip() != lines[0]
    ids = json.loads(state.read_text())["ids"]
    assert ids[f"csaf-toolkit:{human.stdout.strip()}"]["ticket"] == "human"


@pytest.mark.parametrize("seeded", [False, True])
@pytest.mark.parametrize("db", ["", "nope"])
def test_req14_f_agent_ids_unknown_db(workspace, tmp_path, db, seeded):
    ws = workspace()
    state = ws.sys / ".orchestra" / "state.json"
    if seeded:
        state.parent.mkdir(exist_ok=True)
        state.write_text('{"ids": {}, "notified": ["n"]}', encoding="utf-8")
    before = state.read_bytes() if seeded else None
    r = run_agentcli(tmp_path, "ids", "REQ-", config=ws.sys / "orch.toml", db=db)
    assert r.returncode == 2
    assert r.stderr.decode().startswith("orch-agent ids: ")
    assert r.stdout == b""
    assert not (ws.sys / ".orchestra" / "state.lock").exists()
    if seeded:
        assert state.read_bytes() == before
    else:
        assert not state.exists()


@pytest.mark.parametrize(
    "args",
    [
        *[
            (p,)
            for p in (
                "--open-files-in-pager=touch x",
                "-e",
                "REQ-;x",
                "--x",
                "R.*",
                "REQ-$(id)",
            )
        ],
        *[("REQ-", "--count", c) for c in ("21", "0", "x", "-1")],
    ],
)
def test_req14_f_agent_ids_invalid_input_changes_nothing(workspace, tmp_path, args):
    ws = workspace()
    state = ws.sys / ".orchestra" / "state.json"
    state.parent.mkdir(exist_ok=True)
    state.write_text('{"ids": {}, "notified": ["n"]}', encoding="utf-8")
    before = state.read_bytes()
    r = run_agentcli(tmp_path, "ids", *args, config=ws.sys / "orch.toml")
    assert r.returncode == 2
    assert r.stdout == b""
    assert state.read_bytes() == before
    assert not (tmp_path / "x").exists() and not (ws.sys / "x").exists()


def test_broken_machine_file_does_not_stop_the_agent_channel(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    machine = tmp_path / "machine.toml"
    machine.write_text("not [valid toml")
    env = {
        "ORCH_MACHINE_CONFIG": str(machine),
        "ORCH_RESULT_FILE": str(tmp_path / ".orch-result.json"),
    }
    config = ws.sys / "orch.toml"
    r = run_agentcli(
        tmp_path, "ask", "--blocks", tid, "--question", "Q?", config=config, extra_env=env
    )
    assert r.returncode == 0, r.stderr
    data = json.dumps({"status": "done", "summary": "ok"}).encode()
    r = run_agentcli(tmp_path, "result", data=data, config=config, extra_env=env)
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / ".orch-result.json").read_text())["status"] == "done"
