"""REQ-24 (ADR-0008): `orch-agent ask` and `backlog` read their free text as JSON on stdin."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import beads_orch
from beads_orch.adapters.agents import write_agent_wrapper
from beads_orch.adapters.beads.bd import key_part
from beads_orch.app.agents import render
from beads_orch.platform.config import C
from tests.conftest import PROC_DEADLINE

pytestmark = pytest.mark.component("runner")

SRC = str(Path(beads_orch.__file__).parent.parent)
PROMPT_DIR = Path(beads_orch.__file__).parent / "prompts"
T = 'x "&calc&" %PATH% ^ | y'
BOM = b"\xef\xbb\xbf"
LONG = "Z" * 60
DB = "csaf-toolkit"


def agent_env(ws, log=None):
    env = os.environ | {
        "PYTHONPATH": SRC,
        "ORCH_AGENT_CONFIG": str(ws.sys / "orch.toml"),
        "ORCH_DB": DB,
    }
    if log is not None:
        env["FAKE_BD_LOG"] = str(log)
    return env


def run_agent(ws, *args, data=b"", log=None, cwd=None):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch.app.cli.agent", *args],
        cwd=cwd or ws.root,
        env=agent_env(ws, log),
        input=data,
        capture_output=True,
    )


def payload(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def store(ws):
    d = ws.sys / ".orchestra" / "questions"
    return {p.name: p.read_bytes() for p in d.glob("*.json")} if d.exists() else {}


def calls(log):
    if not log.exists():
        return []
    return [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]


def verbs(log):
    return [c[0] for c in calls(log)]


def findings(ws):
    return [x for x in ws.issues(DB).values() if "backlog" in x["labels"]]


def questions(ws):
    return [x for x in ws.issues(DB).values() if "question" in x["labels"]]


def test_req24_a_ask_free_text_arrives_byte_identical(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    obj = {"question": T, "context": T, "option": ["A=" + T, "B=y"], "suggest": "A"}
    r = run_agent(ws, "ask", "--blocks", tid, "--answerer", "opus", data=payload(obj), log=log)
    assert r.returncode == 0, r.stderr
    saved = [json.loads(b) for b in store(ws).values()]
    assert len(saved) == 1
    q = saved[0]
    assert q["question"] == T
    assert q["context"] == T
    assert q["options"]["A"] == T
    assert q["options"]["B"] == "y"
    assert q["suggest"] == "A"
    creates = [c for c in calls(log) if c[0] == "create"]
    assert len(creates) == 1
    assert "Question: " + T[:60] in creates[0]


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe wrapper")
def test_req24_b_cmd_wrapper_runs_no_second_command(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    bin_dir = tmp_path / "wrapper-bin"
    write_agent_wrapper(bin_dir)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    question = T + " & type nul > marker &"
    obj = {"question": question, "context": T, "option": ["A=" + T, "B=y"], "suggest": "A"}
    log = tmp_path / "bd.log"
    r = subprocess.run(
        [str(bin_dir / "orch-agent.cmd"), "ask", "--blocks", tid, "--answerer", "opus"],
        cwd=cwd,
        env=agent_env(ws, log),
        input=payload(obj),
        capture_output=True,
    )
    assert r.returncode == 0, r.stderr
    saved = [json.loads(b) for b in store(ws).values()]
    assert [q["question"] for q in saved] == [question]
    assert saved[0]["options"]["A"] == T
    assert not (cwd / "marker").exists()
    ref_log = tmp_path / "ref.log"
    ref = run_agent(
        ws, "ask", "--blocks", tid, "--answerer", "opus", data=payload(obj), log=ref_log
    )
    assert ref.returncode == 0, ref.stderr
    assert verbs(log) == verbs(ref_log)


ASK_INVALID = {
    "array": (payload([1]), ()),
    "string": (payload("q"), ()),
    "unknown_key": (payload({"question": "q", "blocks": "X", LONG: 1}), ()),
    "question_int": (payload({"question": 1}), ()),
    "question_null": (payload({"question": None}), ()),
    "option_string": (payload({"question": "q", "option": "A=" + LONG}), ()),
    "option_no_equals": (payload({"question": "q", "option": ["A" + LONG]}), ()),
    "blank_question": (payload({"question": " "}), ()),
    "empty_object": (payload({}), ()),
    "empty_stdin": (b"", ()),
    "invalid_json": (b'{"question": "' + LONG.encode() + b'" x}', ()),
    "invalid_utf8": (b"\xff", ()),
    "nul": (payload({"question": LONG + "\u0000b"}), ()),
    "stdin_plus_context": (payload({"question": LONG}), ("--context", "c")),
    "stdin_plus_option": (payload({"question": "q"}), ("--option", "A=x")),
    "stdin_plus_suggest": (payload({"question": "q"}), ("--suggest", "A")),
    "surrogate": (b'{"question": "' + LONG.encode() + b'\\ud800"}', ()),
}


@pytest.mark.parametrize("name", sorted(ASK_INVALID))
def test_req24_c_rejects_invalid_stdin(workspace, tmp_path, name):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    data, extra = ASK_INVALID[name]
    log = tmp_path / "bd.log"
    before = store(ws)
    r = run_agent(ws, "ask", "--blocks", tid, "--answerer", "opus", *extra, data=data, log=log)
    err = r.stderr.decode("utf-8", "replace")
    assert r.returncode == 2, err
    assert len(err.strip().splitlines()) == 1, err
    assert err.startswith("orch-agent ask:"), err
    assert LONG not in err
    assert not {"create", "dep"} & set(verbs(log))
    assert store(ws) == before
    assert questions(ws) == []


def test_req24_c_prime_open_pipe_ignored(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "beads_orch.app.cli.agent",
            "ask",
            "--blocks",
            tid,
            "--answerer",
            "opus",
            "--question",
            "q",
        ],
        cwd=ws.root,
        env=agent_env(ws),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.wait(timeout=PROC_DEADLINE) == 0, proc.stderr.read()
    finally:
        proc.stdin.close()
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()
        proc.stderr.close()
    assert [json.loads(b)["question"] for b in store(ws).values()] == ["q"]


def test_req24_c_prime_open_pipe_ignored_for_backlog(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "beads_orch.app.cli.agent",
            "backlog",
            "--from",
            tid,
            "--title",
            "t",
        ],
        cwd=ws.root,
        env=agent_env(ws),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.wait(timeout=PROC_DEADLINE) == 0, proc.stderr.read()
    finally:
        proc.stdin.close()
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()
        proc.stderr.close()
    assert [f["title"] for f in findings(ws)] == ["t"]


def test_req24_c_double_prime_bom_is_accepted(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    data = BOM + payload({"question": T, "context": "é"})
    r = run_agent(ws, "ask", "--blocks", tid, "--answerer", "opus", data=data)
    assert r.returncode == 0, r.stderr
    saved = [json.loads(b) for b in store(ws).values()]
    assert [(q["question"], q["context"]) for q in saved] == [(T, "é")]


def test_req24_c_defaults_for_omitted_keys(workspace):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    r = run_agent(ws, "ask", "--blocks", tid, "--answerer", "opus", data=payload({"question": "q"}))
    assert r.returncode == 0, r.stderr
    q = next(json.loads(b) for b in store(ws).values())
    assert (q["context"], q["options"], q["suggest"]) == ("", {}, "")


def test_req24_e_backlog_free_text_arrives_byte_identical(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    data = payload({"title": T, "details": T})
    r = run_agent(ws, "backlog", "--from", tid, data=data, log=log)
    assert r.returncode == 0, r.stderr
    (f,) = findings(ws)
    assert f["title"] == T[:72]
    assert f["description"].startswith(T)
    again = run_agent(ws, "backlog", "--from", tid, data=data, log=log)
    assert again.returncode == 0, again.stderr
    arg = run_agent(ws, "backlog", "--from", tid, "--title", T, "--details", T, log=log)
    assert arg.returncode == 0, arg.stderr
    assert len(findings(ws)) == 1
    assert verbs(log).count("create") == 1


def test_req24_e_backlog_stdin_title_cut_to_72(workspace):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    title = "t" * 100
    r = run_agent(ws, "backlog", "--from", tid, data=payload({"title": title}))
    assert r.returncode == 0, r.stderr
    assert [f["title"] for f in findings(ws)] == [title[:72]]


BACKLOG_INVALID = {
    "title_int": (payload({"title": 1}), ()),
    "title_null": (payload({"title": None}), ()),
    "unknown_type": (payload({"title": "t", "type": "bug"}), ()),
    "unknown_from": (payload({"title": "t", "from": "X"}), ()),
    "stdin_plus_details": (payload({"title": LONG}), ("--details", "d")),
    "details_int": (payload({"title": "t", "details": 1}), ()),
    "blank_title": (payload({"title": " "}), ()),
    "empty_object": (payload({}), ()),
    "array": (payload([1]), ()),
    "empty_stdin": (b"", ()),
    "invalid_json": (b'{"title": "' + LONG.encode() + b'" x}', ()),
    "invalid_utf8": (b"\xff", ()),
    "nul": (payload({"title": LONG + "\u0000b"}), ()),
}


@pytest.mark.parametrize("name", sorted(BACKLOG_INVALID))
def test_req24_e_backlog_rejects_invalid_stdin(workspace, tmp_path, name):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    data, extra = BACKLOG_INVALID[name]
    log = tmp_path / "bd.log"
    r = run_agent(ws, "backlog", "--from", tid, *extra, data=data, log=log)
    err = r.stderr.decode("utf-8", "replace")
    assert r.returncode == 2, err
    assert len(err.strip().splitlines()) == 1, err
    assert err.startswith("orch-agent backlog:"), err
    assert LONG not in err
    assert "create" not in verbs(log)
    assert findings(ws) == []


def _render_all(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    return {
        p.name: render({"prompt": p.name}, DB, TICKET="x-1")
        for p in sorted(PROMPT_DIR.glob("*.md"))
    }


FLAGS = re.compile(r"--(question|context|option|suggest|title|details)\b")
CALL = re.compile(r"orch-agent (ask|backlog)\b[^\n]*")


def test_req24_f_bundled_prompts_use_the_stdin_form(workspace):
    rendered = _render_all(workspace)
    callers = {n: CALL.findall(t) for n, t in rendered.items() if CALL.search(t)}
    assert callers, "no bundled prompt calls orch-agent ask/backlog"
    for name, text in rendered.items():
        for m in CALL.finditer(text):
            assert not FLAGS.search(m.group(0)), (name, m.group(0))
        if name in callers:
            assert "<<'EOF'" in text, name
            # an inline-code mention without free-text flags is a reference, not a call
            for m in CALL.finditer(text):
                if text[m.start() - 1 : m.start()] == "`":
                    continue
                assert "<<'EOF'" in m.group(0), (name, m.group(0))


def test_req504_finding_with_files(workspace):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    obj = {
        "title": "F",
        "details": "D",
        "files": ["src/beads_orch/gitops.py"],
        "affects": ["setting"],
    }
    r = run_agent(ws, "backlog", "--from", tid, data=payload(obj))
    assert r.returncode == 0, r.stderr
    (f,) = findings(ws)
    assert f["description"] == (
        f"D\n\nFiles: src/beads_orch/gitops.py\nAffects: setting\n\nFound while working on {tid}."
        f"\n\norch-key: backlog:{tid}:{key_part('F')}"
    )


def test_req504_old_form(workspace):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    r = run_agent(ws, "backlog", "--from", tid, "--title", "T", "--details", "D")
    assert r.returncode == 0, r.stderr
    (f,) = findings(ws)
    assert f["description"] == (
        f"D\n\nFound while working on {tid}.\n\norch-key: backlog:{tid}:{key_part('T')}"
    )


@pytest.mark.parametrize(
    ("args", "field"),
    [
        (["--file", "../x.py"], "files"),
        (["--file", "/etc/passwd"], "files"),
        (["--file", "a/../b.py"], "files"),
        (["--file=-rf"], "files"),
        (sum((["--file", f"f{i}.py"] for i in range(21)), []), "files"),
        (["--affects", "adr,nonsense"], "affects"),
    ],
)
def test_req504_bad_field(workspace, args, field):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    r = run_agent(ws, "backlog", "--from", tid, "--title", "T", *args)
    assert r.returncode == 2, r.stderr
    assert f"backlog: {field}:" in r.stderr.decode()
    assert findings(ws) == []


def test_req504_bad_path_on_stdin(workspace):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    r = run_agent(ws, "backlog", "--from", tid, data=payload({"title": "T", "files": ["../x"]}))
    assert r.returncode == 2
    assert "files:" in r.stderr.decode()
    assert findings(ws) == []


@pytest.mark.parametrize(
    ("obj", "needle"),
    [
        ({"title": "T", "files": "a.py"}, '"files" must be an array of strings'),
        ({"title": "T", "files": ["a.py", 3]}, '"files" must be an array of strings'),
        ({"title": "T", "file": ["a.py"]}, "unknown key(s) on stdin: 'file'"),
        ({"title": "T", "affects": "adr"}, '"affects" must be an array of strings'),
        ({"title": "T", "files": ["a\u0000b"]}, '"files" contains a character'),
        ({"title": "T", "files": ["a\nb"]}, "files:"),
        ({"title": "T", "files": ["a b"]}, "files:"),
        ({"title": "T", "files": [""]}, "files:"),
        ({"title": "T", "affects": ["ADR"]}, "affects:"),
        ({"title": "T", "affects": ["secret"]}, "affects:"),
        ({"title": "T", "affects": [""]}, "affects:"),
        ({"title": "T", "files": [f"f{i}" for i in range(21)]}, "files: at most 20"),
    ],
)
def test_req504_bad_stdin_makes_no_bd_call(workspace, tmp_path, obj, needle):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    r = run_agent(ws, "backlog", "--from", tid, data=payload(obj), log=log)
    assert r.returncode == 2, r.stderr
    assert needle in r.stderr.decode()
    assert calls(log) == []
    assert findings(ws) == []


def test_req504_files_on_stdin_and_flag_refused(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    r = run_agent(
        ws,
        "backlog",
        "--from",
        tid,
        "--file",
        "b.py",
        data=payload({"title": "T", "files": ["a.py"]}),
        log=log,
    )
    assert r.returncode == 2, r.stderr
    assert "not both" in r.stderr.decode()
    assert calls(log) == []
    assert findings(ws) == []


@pytest.mark.parametrize(
    "args",
    [
        ["--file", "a b"],
        ["--file", ""],
        ["--file", "a\nb"],
        ["--affects", "ADR"],
        ["--affects", ""],
        ["--affects", "secret"],
        ["--affects", "adr,secret"],
    ],
)
def test_req504_bad_flag_makes_no_bd_call(workspace, tmp_path, args):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    r = run_agent(ws, "backlog", "--from", tid, "--title", "T", *args, log=log)
    assert r.returncode == 2, r.stderr
    assert calls(log) == []
    assert findings(ws) == []


def test_req504_twenty_files_and_duplicates_filed(workspace):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    files = ["a.py", "a.py", *[f"f{i}.py" for i in range(18)]]
    obj = {"title": "T", "files": files, "affects": ["adr", "adr"]}
    r = run_agent(ws, "backlog", "--from", tid, data=payload(obj))
    assert r.returncode == 0, r.stderr
    (f,) = findings(ws)
    assert f"Files: {', '.join(files)}\nAffects: adr\n" in f["description"]
