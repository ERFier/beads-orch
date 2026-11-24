"""REQ-97: an unresolved base merge never reaches a commit, the gate or a review (ADR-0018 D1-D3).

Cases (d) and (f) are proved in tests/test_req_base_sync.py
(`test_trailing_whitespace_without_merge_is_not_a_failure`,
`test_agent_commits_the_resolved_merge_itself`); (a), (b), (c), (c'), (e), (g), (h) are here.
"""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_flow import _state_ticket
from tests.e2e.test_req_base_sync import NOTE, _conflicting, _git, _head, _hook, _ticket

pytestmark = pytest.mark.component("git")

DB = "csaf-toolkit"

MERGING = (
    "import subprocess, os\n"
    "merging = os.path.exists(subprocess.run(['git','rev-parse','--git-path','MERGE_HEAD'],"
    "capture_output=True,text=True).stdout.strip())\n"
)
DONE = 'open(\'.orch-result.json\',\'w\').write(\'{"status":"done","summary":"x"}\')\nEXIT = 0\n'


def _merge_hook(tmp_path, act, dump=None):
    """Dump every prompt (appended); while a merge is in progress run `act` (indented 4)."""
    log = f"open({str(dump)!r}, 'a').write('\\x00RUN\\x00' + p)\n" if dump else ""
    return _hook(tmp_path, MERGING + log + "if merging:\n" + act)


def _issues(ws, prefix):
    return [i for i in ws.issues(DB).values() if i["title"].startswith(prefix)]


def _many(ws, tid, names, tmp_path, act):
    """Branch adds `names` on the first run; develop adds the same names; ticket reopened."""
    ws.orch("run", "--max", "1")
    repo = ws.root / DB
    for n in names:
        (repo / n).write_text("develop\n")
    (repo / "README").write_text("changed on develop\n")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-qm", "Change on develop")
    ws.bd(DB, "label", "remove", tid, "ready-to-merge")
    ws.bd(DB, "update", tid, "--status", "open")
    for m in ws.root.rglob("gate-marker"):
        m.unlink()


def _many_ticket(ws, tmp_path, names, act, extra=""):
    adds = "".join(
        f"if not merging and not os.path.exists({n!r}): open({n!r}, 'w').write('branch\\n')\n"
        for n in names
    )
    hook = _hook(tmp_path, MERGING + adds + "if merging:\n" + act)
    return _ticket(ws, f"{extra}FAKE_HOOK: {hook}")


def _gate_ran(ws):
    return bool(list(ws.root.rglob("gate-marker")))


def test_req97_a_ignored_conflict_fails_without_gate_commit_or_review(workspace, tmp_path):
    ws = workspace()
    dump = tmp_path / "prompts.txt"
    tid = _ticket(
        ws,
        f"FAKE_HOOK: {_merge_hook(tmp_path, '    ' + DONE.replace(chr(10), chr(10) + '    '), dump)}",
    )
    _conflicting(ws, tid)
    before = _head(ws, tid)
    ws.orch("run", "--max", "1")
    st = _state_ticket(ws, DB, tid)
    assert st["attempts"] == 1
    failures = [h for h in st["history"] if "base merge not resolved: README" in h]
    assert len(failures) == 1, st["history"]
    assert not _gate_ran(ws)
    assert _head(ws, tid) == before
    assert not _issues(ws, "Review")
    dump.write_text("")
    ws.orch("run", "--max", "1")
    assert NOTE in dump.read_text().split("\x00RUN\x00")[1]


def test_req97_b_staged_file_with_markers_fails_the_same_way(workspace, tmp_path):
    ws = workspace()
    act = "    subprocess.run(['git','add','README'])\n    " + DONE.replace("\n", "\n    ")
    tid = _ticket(ws, f"FAKE_HOOK: {_merge_hook(tmp_path, act)}")
    _conflicting(ws, tid)
    before = _head(ws, tid)
    ws.orch("run", "--max", "1")
    st = _state_ticket(ws, DB, tid)
    assert st["attempts"] == 1
    assert any("base merge not resolved: README" in h for h in st["history"]), st["history"]
    assert not _gate_ran(ws)
    assert _head(ws, tid) == before
    assert not _issues(ws, "Review")


def test_req97_c_resolution_is_concluded_as_a_merge_commit(workspace):
    ws = workspace()
    tid = _ticket(ws, "FAKE_RESOLVE: ours")
    _conflicting(ws, tid)
    ws.orch("run", "--max", "1")
    head = _head(ws, tid)
    assert len(_git(ws, "rev-list", "--parents", "-n1", head).stdout.split()) == 3
    assert _git(ws, "merge-base", "--is-ancestor", "develop", head, check=False).returncode == 0
    assert _gate_ran(ws)


def test_req97_c_prime_keeping_the_branch_side_of_every_file_is_concluded(workspace, tmp_path):
    ws = workspace()
    names = ["a.txt", "b.txt"]
    # resolve every conflicted file to the branch's side: nothing differs from HEAD
    tid = _many_ticket(ws, tmp_path, names, "    pass\n", "FAKE_RESOLVE: ours\n")
    _many(ws, tid, names, tmp_path, "")
    out = ws.orch("run", "--max", "1")
    head = _head(ws, tid)
    parents = _git(ws, "rev-list", "--parents", "-n1", head).stdout.split()
    assert len(parents) == 3, (out, _state_ticket(ws, DB, tid)["history"])
    assert _git(ws, "merge-base", "--is-ancestor", "develop", head, check=False).returncode == 0
    assert _git(ws, "show", f"{head}:a.txt").stdout == "branch\n"
    assert _gate_ran(ws)
    assert _state_ticket(ws, DB, tid)["attempts"] == 0


def test_req97_e_abort_is_merged_again_and_sent_back_without_attempt(workspace, tmp_path):
    ws = workspace()
    act = "    subprocess.run(['git','merge','--abort'])\n"
    tid = _ticket(ws, f"FAKE_HOOK: {_merge_hook(tmp_path, act)}")
    _conflicting(ws, tid)
    ws.orch("run", "--max", "1")
    st = _state_ticket(ws, DB, tid)
    assert st["conflict_sendbacks"] == 1
    assert st["attempts"] == 0
    assert "conflicts after your run in: README" in st["findings"]
    assert any(h.startswith("Sent back:") for h in st["history"]), st["history"]
    assert not _gate_ran(ws)
    assert not _issues(ws, "Review")


SPY = """
import json
import subprocess

_Popen = subprocess.Popen


class Popen(_Popen):
    def __init__(self, args, *a, **k):
        with open({log!r}, "a", encoding="utf-8") as f:
            f.write(json.dumps({{"list": isinstance(args, (list, tuple)), "shell": k.get("shell"),
                                "args": args if isinstance(args, (list, tuple)) else [args]}}) + "\\n")
        super().__init__(args, *a, **k)


subprocess.Popen = Popen
"""


def test_req97_g_hostile_file_name_is_text_only(workspace, tmp_path):
    log = tmp_path / "popen.jsonl"
    ws = workspace(plugin_files=["plugins/p.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "p.py").write_text(SPY.format(log=str(log)), encoding="utf-8")
    name = "$(touch pwned).md"
    tid = _many_ticket(ws, tmp_path, [name], "    " + DONE.replace("\n", "\n    "))
    _many(ws, tid, [name], tmp_path, "")
    ws.orch("run", "--max", "1")
    st = _state_ticket(ws, DB, tid)
    assert st["attempts"] == 1
    assert any("base merge not resolved" in h and name in h for h in st["history"]), st["history"]
    assert not list(ws.root.rglob("pwned"))
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert any(str(r["args"][0]).rsplit("/", 1)[-1] == "git" for r in rows)
    for r in rows:  # every subprocess is an argument list, none through a shell
        assert r["list"] and not r["shell"], r
        assert r["args"][0] != "pwned"


def test_req97_h_thirty_conflicts_are_cut_to_twenty(workspace, tmp_path):
    names = [f"f{i:02d}.txt" for i in range(30)]
    ws = workspace()
    tid = _many_ticket(ws, tmp_path, names, "    " + DONE.replace("\n", "\n    "))
    _many(ws, tid, names, tmp_path, "")  # README conflicts too: 31 paths
    ws.orch("run", "--max", "1")
    st = _state_ticket(ws, DB, tid)
    assert st["attempts"] == 1
    h = next(h for h in st["history"] if "base merge not resolved" in h)
    assert sum(n in h for n in [*names, "README"]) == 20, h
    assert "(+11 more)" in h, h
