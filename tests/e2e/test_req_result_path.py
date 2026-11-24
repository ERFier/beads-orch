"""Security test cases REQ-77 (e)-(h) and REQ-94 (a)-(c): the single result path (ADR-0017).

Each test starts `orch` against the fakes. The workspace's `prompts_dir` holds copies of the
bundled prompts with one extra line `RESULT_PATH_IS: $RESULT_PATH`, so the placeholder shows in
what the agent receives; a `FAKE_HOOK` script records argv, env and cwd of every run. Nothing
here calls a real model.
"""

from __future__ import annotations

import json
import re
from importlib import resources
from pathlib import Path

import pytest

from beads_orch.app.agents import result_path

pytestmark = pytest.mark.component("runner")

RECORD = (
    "import json, os, sys\n"
    "env = os.environ.get('ORCH_RESULT_FILE', '')\n"
    "with open({dump!r}, 'a') as f:\n"
    "    f.write(json.dumps({{'argv': sys.argv, 'env': dict(os.environ), 'cwd': os.getcwd(),\n"
    "                         'result_exists': os.path.exists('.orch-result.json'),\n"
    "                         'env_file_exists': bool(env) and os.path.exists(env)}}) + '\\n')\n"
)
ASK = (
    "import json, subprocess\n"
    "if '**implementer**' in p.splitlines()[0] and 'Answered questions' not in p:\n"
    "    subprocess.run(orch + ['ask', '--blocks', tid, '--answerer', 'opus'],\n"
    "                   input=json.dumps({{'question': {question!r}}}), text=True, check=True)\n"
    "    EXIT = 0\n"
)
ROLE_MARKS = {
    "work": "**implementer**",
    "review": "**code reviewer**",
    "answer": "You answer a question",
    "plan": "**repo architect**",
}
HOSTILE = "$RESULT_PATH={x} and ${{RESULT_PATH}}"
VALID = json.dumps({"status": "done", "summary": "from elsewhere"})


def _setup(workspace, tmp_path, *, plugin=None, body=""):
    ws = workspace(plugin_files=["plugins/p.py"] if plugin else ())
    if plugin:
        (ws.sys / "plugins").mkdir()
        (ws.sys / "plugins" / "p.py").write_text(plugin, encoding="utf-8")
    prompts = ws.sys / "p"
    prompts.mkdir()
    src = resources.files("beads_orch").joinpath("prompts")
    for f in src.iterdir():
        text = f.read_text(encoding="utf-8")
        (prompts / f.name).write_text(text + "\nRESULT_PATH_IS: $RESULT_PATH\n", encoding="utf-8")
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'system_repo = "sys"', 'system_repo = "sys"\nprompts_dir = "p"', 1
        ),
        encoding="utf-8",
    )
    dump = tmp_path / "dump.jsonl"
    hook = tmp_path / "hook.py"
    hook.write_text(RECORD.format(dump=str(dump)) + body, encoding="utf-8")
    return ws, hook, dump


def _epic(ws):
    """A role-less epic: a plan ticket below it creates siblings, so `bd close` of the plan
    works (beads-orch-psvkl.4: the plan hold keeps the children of a plan whose result was
    never applied)."""
    return ws.bd("csaf-toolkit", "create", "Change", "-t", "epic", "-p", "1")["id"]


def _ticket(ws, hook, extra="", role="impl-simple", parent=None):
    up = ["--parent", parent] if parent else []
    return ws.bd(
        "csaf-toolkit", "create", "Result path", "-t", "task", "-l", f"role:{role}", "--metadata",
        '{"test": "true"}',
        "-d",
        f"FAKE_HOOK: {hook}\n{extra}", "-p", "1", *up,
    )["id"]  # fmt: skip


def _rows(dump):
    if not dump.exists():
        return []
    return [json.loads(x) for x in dump.read_text(encoding="utf-8").splitlines()]


def _prompt(row):
    return row["argv"][row["argv"].index("-p") + 1]


def _role(row):
    first = _prompt(row).splitlines()[0]
    for name, mark in ROLE_MARKS.items():
        if mark in first:
            return name
    return None


def _named(row):
    """The value the prompt's `RESULT_PATH_IS:` line (the finish section here) names."""
    m = re.search(r"^RESULT_PATH_IS: (.*)$", _prompt(row), re.MULTILINE)
    assert m, "no RESULT_PATH_IS line in the prompt"
    return m.group(1)


def _state(ws, tid):
    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text(encoding="utf-8"))["tickets"].get(f"csaf-toolkit:{tid}")


def _of(rows, role):
    found = [r for r in rows if _role(r) == role]
    assert found, f"no {role} run recorded; roles: {[_role(r) for r in rows]}"
    return found[0]


def _run_all(ws, rounds=4):
    for _ in range(rounds):
        ws.orch("run", "--max", "1")


# ------------------------------------------------------------------ REQ-77 (e)


def test_req77_e_placeholder_in_a_ticket_leaves_the_result_path_unchanged(workspace, tmp_path):
    x = tmp_path / "x"
    ws, hook, dump = _setup(workspace, tmp_path)
    tid = _ticket(ws, hook, f"$RESULT_PATH={x}\n")
    out = ws.orch("run", "--max", "1")
    runs = [r for r in _rows(dump) if r["env"]["ORCH_TICKET"] == tid]
    assert len(runs) == 1
    run = runs[0]
    expected = str(result_path(run["cwd"]))
    assert run["env"]["ORCH_RESULT_FILE"] == expected
    assert _named(run) == expected
    assert f"$RESULT_PATH={x}" in _prompt(run)  # the ticket text is data, kept literally
    assert f"{tid}: done, review" in out
    assert not x.exists()


# ------------------------------------------------------------------ REQ-77 (f)

OTHER = (
    "import os\n"
    "os.makedirs({other!r}, exist_ok=True)\n"
    "open(os.path.join({other!r}, '.orch-result.json'), 'w').write({valid!r})\n"
    "EXIT = 0\n"
)


def test_req77_f_result_written_to_another_path_is_unfinished_and_never_read(workspace, tmp_path):
    other = tmp_path / "other"
    ws, hook, dump = _setup(workspace, tmp_path, body=OTHER.format(other=str(other), valid=VALID))
    tid = _ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    stray = other / ".orch-result.json"
    assert stray.read_text(encoding="utf-8") == VALID  # still there and unchanged
    assert f"{tid}: done" not in out
    st = _state(ws, tid)
    assert any("no result file" in h for h in st["history"]), st["history"]
    assert st["attempts"] == 1
    assert ws.issues("csaf-toolkit")[tid]["status"] != "closed"
    assert not any(r["result_exists"] for r in _rows(dump))


# ------------------------------------------------------------------ REQ-77 (g)


def test_req77_g_symlinked_cwd_gives_the_resolved_path_and_drops_a_stale_file(workspace, tmp_path):
    ws, hook, dump = _setup(workspace, tmp_path)
    real = tmp_path / "real-snapshot"
    real.mkdir()
    stale = real / ".orch-result.json"
    stale.write_text(VALID, encoding="utf-8")
    (ws.root / ".orch-snapshot").symlink_to(real, target_is_directory=True)
    wt_real = tmp_path / "real-wt"
    wt_real.mkdir()
    (ws.root / ".orch-worktrees").symlink_to(wt_real, target_is_directory=True)
    plan = _ticket(ws, hook, role="plan", parent=_epic(ws))
    ws.orch("run", "--max", "1")
    rows = [r for r in _rows(dump) if r["env"]["ORCH_TICKET"] == plan]
    assert len(rows) == 1
    run = rows[0]
    assert run["cwd"] == str(real.resolve())
    assert run["env"]["ORCH_RESULT_FILE"] == str(real.resolve() / ".orch-result.json")
    assert (ws.root / ".orch-snapshot").is_symlink()
    assert run["result_exists"] is False  # the stale file was gone when the agent started
    assert run["env_file_exists"] is False
    # a work run reached through the symlinked worktree root: the resolved path as well
    work = _ticket(ws, hook)
    ws.orch("run", "--max", "1")
    wrows = [r for r in _rows(dump) if r["env"]["ORCH_TICKET"] == work]
    assert wrows
    wrun = wrows[0]
    assert wrun["cwd"].startswith(str(wt_real.resolve()))
    assert wrun["env"]["ORCH_RESULT_FILE"] == str(Path(wrun["cwd"]).resolve() / ".orch-result.json")
    assert _named(wrun) == wrun["env"]["ORCH_RESULT_FILE"]
    assert str(ws.root / ".orch-worktrees") not in wrun["env"]["ORCH_RESULT_FILE"]
    assert not wrun["result_exists"]


# ------------------------------------------------------------------ REQ-77 (h)

ELSEWHERE = """
from pathlib import Path
from beads_orch.adapters import agents as _adapter_agents
from beads_orch.app import agents

agents.result_path = lambda cwd: Path({elsewhere!r}) / ".orch-result.json"
"""


def test_req77_h_one_source_for_the_env_value_the_unlink_and_the_read(workspace, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    stale = elsewhere / ".orch-result.json"
    stale.write_text("stale", encoding="utf-8")
    ws, hook, dump = _setup(workspace, tmp_path, plugin=ELSEWHERE.format(elsewhere=str(elsewhere)))
    tid = _ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    runs = [r for r in _rows(dump) if r["env"]["ORCH_TICKET"] == tid]
    assert len(runs) == 1
    run = runs[0]
    assert run["env"]["ORCH_RESULT_FILE"] == str(stale)  # the env value follows it
    assert run["env_file_exists"] is False  # the unlink followed it: the stale file was gone
    assert run["result_exists"] is False
    assert f"{tid}: done, review" in out  # the read followed it: the fake's result was used
    assert not (Path(run["cwd"]) / ".orch-result.json").exists()  # nothing was read from cwd


# ------------------------------------------------------------------ REQ-94 (a)


def _all_roles(ws, tmp_path, hook, dump):
    """Run a work (then its review), an answer and a plan run; return the rows by role."""
    work = _ticket(ws, hook, "Ask: yes\n")
    plan = _ticket(ws, hook, role="plan", parent=_epic(ws))
    _run_all(ws, 8)
    rows = _rows(dump)
    assert {_role(r) for r in rows} >= {"work", "review", "answer", "plan"}, [
        _role(r) for r in rows
    ]
    assert work and plan
    return rows


def _ask_ws(workspace, tmp_path, x=None):
    question = "Which one?" if x is None else HOSTILE.format(x=x)
    return _setup(workspace, tmp_path, body=ASK.format(question=question))


def test_req94_a_no_literal_placeholder_is_left_at_any_call_site(workspace, tmp_path):
    ws, hook, dump = _ask_ws(workspace, tmp_path)
    rows = _all_roles(ws, tmp_path, hook, dump)
    for role in ("work", "review", "answer", "plan"):
        prompt = _prompt(_of(rows, role))
        assert "$RESULT_PATH" not in prompt and "${RESULT_PATH}" not in prompt, role
        assert re.search(r"^RESULT_PATH_IS: /.*/\.orch-result\.json$", prompt, re.MULTILINE), role


# ------------------------------------------------------------------ REQ-94 (b)


def test_req94_b_each_role_names_its_own_resolved_path(workspace, tmp_path):
    ws, hook, dump = _ask_ws(workspace, tmp_path)
    rows = _all_roles(ws, tmp_path, hook, dump)
    snap = str(Path(ws.root / ".orch-snapshot").resolve() / ".orch-result.json")
    for role in ("work", "review"):
        run = _of(rows, role)
        wt = Path(run["cwd"])
        assert wt.parent.parent == (ws.root / ".orch-worktrees").resolve()
        expected = str(wt.resolve() / ".orch-result.json")
        assert _named(run) == expected == run["env"]["ORCH_RESULT_FILE"], role
    for role in ("answer", "plan"):
        run = _of(rows, role)
        assert _named(run) == snap == run["env"]["ORCH_RESULT_FILE"], role


# ------------------------------------------------------------------ REQ-94 (c)


def test_req94_c_placeholder_text_in_a_ticket_and_a_question_stays_data(workspace, tmp_path):
    x = tmp_path / "x"
    ws, hook, dump = _ask_ws(workspace, tmp_path, x)
    text = HOSTILE.format(x=x)
    work = _ticket(ws, hook, text + "\n")
    epic = _epic(ws)
    plan = _ticket(ws, hook, text + "\n", role="plan", parent=epic)
    _run_all(ws, 8)
    rows = _rows(dump)
    for role in ("work", "answer", "plan"):
        run = _of(rows, role)
        prompt = _prompt(run)
        assert f"$RESULT_PATH={x}" in prompt and "${RESULT_PATH}" in prompt, role
        assert _named(run) == run["env"]["ORCH_RESULT_FILE"], role
        assert str(x) not in run["env"]["ORCH_RESULT_FILE"], role
        assert _named(run) != str(x / ".orch-result.json")
    for r in rows:
        assert _named(r) == str(result_path(r["cwd"])) == r["env"]["ORCH_RESULT_FILE"]
    assert _of(rows, "answer")["cwd"] == str((ws.root / ".orch-snapshot").resolve())
    # the read path is unchanged: both tickets were processed from their own result files
    assert not _state(ws, work)["history"]
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[work]["labels"]
    issues = ws.issues("csaf-toolkit")
    # the plan result was read and used: its tickets are siblings below the change epic
    assert any(i.startswith(f"{epic}.") and i != plan for i in issues), sorted(issues)
    assert not x.exists()
