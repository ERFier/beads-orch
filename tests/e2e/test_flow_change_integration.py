"""Integration branches end to end (ADR-0019): tickets of a change run on feature/<name>."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from tests.e2e.test_openspec import CHANGE, add_change

pytestmark = pytest.mark.component("change")

REPO = "csaf-toolkit"
BRANCH = "feature/add-json-export"
KEY = f"{REPO}:{CHANGE}"


def _git(ws, *args, repo=REPO):
    return subprocess.run(
        ["git", *args],
        cwd=ws.root / repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _rev(ws, ref):
    return _git(ws, "rev-parse", ref)


RESOLVER = '[roles.merge-resolve]\nlevel = "repo"\nkind = "work"\ntool = "fake"\n'
RESOLVER += 'prompt = "merge-resolver.md"\nreview_role = "review"\n'


def _configure(
    ws,
    *,
    integration=True,
    approval=True,
    gate="true",
    resolver=False,
    record_checkout: Path | None = None,
    record_merge_head: Path | None = None,
):
    """integration_branches on, and the fake agent wrapped to save each prompt it receives.
    With resolver, a resolver role (reviewed by the fake code reviewer) is the repo's
    integration_conflict_role. With record_checkout, each agent start appends the agent's cwd
    and whether landed.txt exists there to that file; record_merge_head does the same for
    its cwd and MERGE_HEAD (or none)."""
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    key = "integration_branches = true\n" if integration else ""
    if resolver:
        key += 'integration_conflict_role = "merge-resolve"\n'
        text += "\n" + RESOLVER
    text = text.replace(
        'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"',
        f"require_approval = {str(approval).lower()}\n{key}test_command = {json.dumps(gate)}\n"
        'adr_dir = "docs/adr"',
        1,
    )
    prompts = ws.root / "prompts"
    prompts.mkdir(exist_ok=True)
    record = ""
    if record_checkout is not None:
        record = (
            'printf \'%s %s\\n\' "$PWD" "$(test -f landed.txt && echo yes || echo no)" '
            f">> {shlex.quote(str(record_checkout))}; "
        )
    if record_merge_head is not None:  # cwd and MERGE_HEAD (or none) of each agent start
        record += (
            'printf \'%s %s\\n\' "$PWD" "$(git rev-parse -q --verify MERGE_HEAD || echo none)" '
            f">> {shlex.quote(str(record_merge_head))}; "
        )
    script = f'printf %s "$1" > "{prompts}/$$.txt"; {record}exec agent -p "$1"'
    for tool in ("fake", "qwen"):
        text = text.replace(
            f'[tools.{tool}]\ncmd = ["agent", "-p", "{{prompt}}"]',
            f'[tools.{tool}]\ncmd = ["sh", "-c", {json.dumps(script)}, "wrap", "{{prompt}}"]',
        )
    path.write_text(text, encoding="utf-8")
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Configure", repo="sys")


def _state(ws):
    return json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))


def _titled(ws, prefix):
    return {i: x for i, x in ws.issues(REPO).items() if x["title"].startswith(prefix)}


def _plan(ws):
    add_change(ws)
    ws.orch("plan", "--repo", REPO, "--change", "add-json-export")


def _develop_commits(ws):
    return _git(ws, "rev-list", "--count", "develop")


def _drive(ws, rounds=12):
    """Run passes until the first Implement ticket is closed; never approve."""
    out = ""
    for _ in range(rounds):
        out += ws.orch("run", "--once")
        if any(x["status"] == "closed" for x in _titled(ws, "Implement spec task").values()):
            return out
    raise AssertionError("no member ticket was merged")


def test_member_runs_on_integration_branch_and_merges_without_approval(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    develop = _rev(ws, "develop")
    out = _drive(ws)

    assert f"merged into {REPO}/{BRANCH}" in out
    assert _rev(ws, "develop") == develop
    assert _git(ws, "rev-parse", "--verify", f"refs/heads/{BRANCH}")
    assert _git(ws, "merge-base", "--is-ancestor", develop, BRANCH) == ""
    assert _rev(ws, BRANCH) != develop
    closed = [x for x in _titled(ws, "Implement spec task").values() if x["status"] == "closed"]
    assert closed
    assert "ready-to-merge" not in json.dumps(closed)
    assert _state(ws)["specs"][KEY]["integration_branch"] == BRANCH
    # the first member's branch started from the integration branch (fork point on it)
    log = _git(ws, "log", "--first-parent", "--format=%s", BRANCH)
    assert "Merge branch 'feature/" in log and f"into {BRANCH}" in log


def test_worker_prompt_names_the_integration_branch_as_base(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    ws.orch("run", "--once")
    texts = [p.read_text(encoding="utf-8") for p in (ws.root / "prompts").glob("*.txt")]
    assert texts
    assert any(BRANCH in t for t in texts)
    assert not any(
        "`develop`" in t and "base branch" in t.lower() and BRANCH not in t for t in texts
    )


def _drive_one_member(ws, rounds=20):
    """One ticket per pass, until the first Implement ticket is closed; never approve."""
    for _ in range(rounds):
        ws.orch("run", "--once", "--max", "1")
        if any(x["status"] == "closed" for x in _titled(ws, "Implement spec task").values()):
            return
    raise AssertionError("no member ticket was merged")


def _land_on_develop(ws, *names):
    """A commit on develop (as another change landing); the same file name as a member's
    work makes it conflict."""
    for name in names:
        (ws.root / REPO / name).write_text("landed\n", encoding="utf-8")
    _git(ws, "add", ".")
    _git(ws, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "Landed")


def _contains_develop(ws):
    r = subprocess.run(
        ["git", "merge-base", "--is-ancestor", "develop", BRANCH],
        cwd=ws.root / REPO,
        capture_output=True,
        check=False,
    )
    return r.returncode == 0


def _held_members(ws):
    """Members not started yet: a change held by a base conflict keeps them from running."""
    return [i for i, x in _titled(ws, "Implement spec task").items() if x["status"] == "open"]


def _awaiting_review(ws):
    return [
        i for i, x in _titled(ws, "Implement spec task").items() if "awaiting-review" in x["labels"]
    ]


def _member_states(ws):
    return {i: x["status"] for i, x in _titled(ws, "Implement spec task").items()}


def test_integration_branch_follows_a_base_that_moved(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    _drive_one_member(ws)
    _land_on_develop(ws, "landed.txt")
    assert not _contains_develop(ws)
    before = len([x for x in _states(ws) if x == "closed"])
    for _ in range(8):
        ws.orch("run", "--once")
        if len([x for x in _states(ws) if x == "closed"]) > before:
            break
    assert _contains_develop(ws)
    assert (_git(ws, "show", f"{BRANCH}:landed.txt")) == "landed"
    assert "conflict" not in _state(ws)["specs"][KEY]


def _attempts(ws):
    """Attempts of the member tickets that were attempted, by ticket (a state entry with
    0 attempts only means the loop looked at the ticket, which the dispatch order may do)."""
    ids = set(_member_states(ws))
    return {
        k: v["attempts"]
        for k, v in _state(ws)["tickets"].items()
        if k.split(":")[-1] in ids and v["attempts"]
    }


def _states(ws):
    return list(_member_states(ws).values())


def test_conflicting_base_holds_the_change_until_the_human_merges_it(workspace, tmp_path):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    _drive_one_member(ws)
    _land_on_develop(ws, "1.1.py", "1.2.py", "2.1.py")
    members, branch = _member_states(ws), _rev(ws, BRANCH)
    attempts = _attempts(ws)
    out = ""
    for _ in range(4):
        out += ws.orch("run", "--once")

    rec = _state(ws)["specs"][KEY]
    assert rec["conflict"] and all(p.endswith(".py") for p in rec["conflict"])
    assert _member_states(ws) == members
    assert _attempts(ws) == attempts
    assert _rev(ws, BRANCH) == branch
    assert "needs-human" in ws.issues(REPO)[rec["epic"]]["labels"]
    assert "held by change" in out and rec["conflict"][0] in out

    manual = tmp_path / "manual"
    _git(ws, "worktree", "add", "-q", "--detach", str(manual), BRANCH)
    merge = subprocess.run(
        [
            "git",
            "-c",
            "user.name=T",
            "-c",
            "user.email=t@example.com",
            "merge",
            "-X",
            "ours",
            "--no-edit",
            "develop",
        ],
        cwd=manual,
        capture_output=True,
        text=True,
        check=True,
    )
    assert merge.returncode == 0
    _git(
        ws,
        "branch",
        "-f",
        BRANCH,
        subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=manual, capture_output=True, text=True, check=True
        ).stdout.strip(),
    )
    _git(ws, "worktree", "remove", "--force", str(manual))

    for _ in range(8):
        ws.orch("run", "--once")
        if _state(ws)["specs"][KEY].get("conflict") is None and (
            len([x for x in _states(ws) if x == "closed"]) > 1
        ):
            break
    rec = _state(ws)["specs"][KEY]
    assert "conflict" not in rec
    assert "needs-human" not in ws.issues(REPO)[rec["epic"]]["labels"]
    assert len([x for x in _states(ws) if x == "closed"]) > 1


def _resolution(ws):
    return _titled(ws, f"Merge develop into {BRANCH}")


def _conflict_setup(ws, monkeypatch, mode, land=True):
    monkeypatch.setenv("FAKE_RESOLVER", mode)
    _configure(ws, resolver=True)
    _plan(ws)
    _drive_one_member(ws)
    if land:
        _land_on_develop(ws, "1.1.py", "1.2.py", "2.1.py")


def test_agent_resolves_a_base_conflict_and_the_held_member_runs(workspace, monkeypatch):
    ws = workspace()
    _conflict_setup(ws, monkeypatch, "union")
    members = _member_states(ws)
    held, waiting = _held_members(ws), _awaiting_review(ws)
    out = ""
    for _ in range(12):
        out += ws.orch("run", "--once")
        rec = _state(ws)["specs"][KEY]
        if (
            _contains_develop(ws)
            and "conflict" not in rec
            and (len([x for x in _states(ws) if x == "closed"]) > 1)
        ):
            break
    rec = _state(ws)["specs"][KEY]
    ((tid, ticket),) = _resolution(ws).items()
    assert ticket["status"] == "closed" and "role:merge-resolve" in ticket["labels"]
    assert ticket.get("close_reason") == f"Merged into {BRANCH}"
    assert "base conflict resolved" in out
    # the hold: until the conflict is resolved only the resolution ticket and its review run
    # (a whole episode and the held members fit in one pass, so the order is read from the log)
    before = out.split("base conflict resolved")[0]
    assert held and all(f"{i}: held by change" in before for i in held)
    # a member already in review is not held: its review runs, its merge waits in the queue
    # (merges run in the merge queue job, ADR-0052)
    started = re.findall(rf"(\S+) \({REPO}\): starting", before)
    started = [x for x in started if x not in {f"{w}.1" for w in waiting}]
    assert len(started) == 2 and started[0] == tid and not set(started) & set(held)
    # (the sync of the open changes finds the conflict before the merge queue is reached, so a
    # waiting member's merge is held without a "merge waits" line)
    assert re.findall(r"(\S+): merged into", before) == [tid]
    assert _contains_develop(ws)
    assert "conflict" not in rec
    assert _git(ws, "show", f"{BRANCH}:1.1.py").count("x") == 1 and "landed" in _git(
        ws, "show", f"{BRANCH}:1.1.py"
    )
    assert (
        f"Merge branch 'develop' into {BRANCH}"
        in _git(ws, "log", "--format=%s", BRANCH).splitlines()
    )
    assert len([x for x in _states(ws) if x == "closed"]) > len(
        [x for x in members.values() if x == "closed"]
    )
    assert "needs-human" not in ws.issues(REPO)[rec["epic"]]["labels"]
    assert f"{rec['epic']}: needs human" not in out


def test_question_of_the_resolver_runs_while_the_change_stays_held(workspace, monkeypatch):
    ws = workspace()
    monkeypatch.setenv("FAKE_RESOLVER", "askopus")
    _configure(ws, resolver=True)
    _plan(ws)
    _drive_one_member(ws)
    _land_on_develop(ws, "1.1.py", "1.2.py", "2.1.py")
    held = _held_members(ws)
    out = ""
    for _ in range(12):
        out += ws.orch("run", "--once")
        if _contains_develop(ws) and "conflict" not in _state(ws)["specs"][KEY]:
            break
    ((tid, _t),) = _resolution(ws).items()
    questions = [i for i, x in ws.issues(REPO).items() if "question" in x["labels"] and i != tid]
    assert len(questions) == 1
    before = out.split("base conflict resolved")[0]
    started = re.findall(rf"(\S+) \({REPO}\): starting", before)
    assert questions[0] in started and tid in started  # the question ran during the hold
    assert held and not set(started) & set(held)
    assert all(f"{i}: held by change" in before for i in held)
    assert _contains_develop(ws)


def test_resolver_out_of_attempts_leaves_the_change_held_without_escalation(workspace, monkeypatch):
    ws = workspace()
    _conflict_setup(ws, monkeypatch, "leave")
    members, branch = _member_states(ws), _rev(ws, BRANCH)
    out = ""
    for _ in range(8):
        out += ws.orch("run", "--once")
        tickets = _resolution(ws)
        if tickets and any("needs-human" in x["labels"] for x in tickets.values()):
            break
    rec = _state(ws)["specs"][KEY]
    ((tid, ticket),) = _resolution(ws).items()
    assert "needs-human" in ticket["labels"] and ticket["status"] != "closed"
    assert _state(ws)["tickets"][f"{REPO}:{tid}"]["attempts"] == 2
    assert f"{tid}: needs human" in out
    assert f"{rec['epic']}: needs human" not in out
    assert "needs-human" not in ws.issues(REPO)[rec["epic"]]["labels"]
    assert rec["conflict"]
    out += ws.orch("run", "--once")
    assert f"{rec['epic']}: needs human" not in out
    assert _member_states(ws) == members
    assert _rev(ws, BRANCH) == branch
    assert not _contains_develop(ws)
    assert len(_resolution(ws)) == 1


def _pass_until_resolution(ws, rounds=4):
    for _ in range(rounds):
        ws.orch("run", "--once")
        if _resolution(ws):
            break
    ((tid, ticket),) = _resolution(ws).items()
    return tid, ticket


def test_resolution_ticket_under_a_ready_to_merge_epic_is_not_merged_empty(workspace, monkeypatch):
    ws = workspace()
    _conflict_setup(ws, monkeypatch, "leave", land=False)
    ws.bd(REPO, "update", _epic(ws), "--add-label", "ready-to-merge")
    _land_on_develop(ws, "1.1.py", "1.2.py", "2.1.py")
    tid, ticket = _pass_until_resolution(ws)
    assert "ready-to-merge" not in ticket["labels"]
    for _ in range(2):
        ws.orch("run", "--once")
    ticket = ws.issues(REPO)[tid]
    assert ticket.get("close_reason") != f"Merged into {BRANCH}"
    assert len(_resolution(ws)) == 1 and not _contains_develop(ws)


def test_resolution_merged_without_the_base_and_an_unmoved_base_ends_with_the_human(
    workspace, monkeypatch
):
    ws = workspace()
    _conflict_setup(ws, monkeypatch, "leave")
    tid, _ = _pass_until_resolution(ws)
    ws.bd(REPO, "close", tid, "--reason", f"Merged into {BRANCH}")
    for _ in range(3):
        ws.orch("run", "--once")
    epic = ws.issues(REPO)[_epic(ws)]
    assert "needs-human" in epic["labels"]
    assert len(_resolution(ws)) == 1 and not _contains_develop(ws)


def _epic(ws):
    return _state(ws)["specs"][KEY]["epic"]


def _drive_to_epic(ws, rounds=30):
    """Run passes until the epic waits with ready-to-merge (or is closed)."""
    for _ in range(rounds):
        ws.orch("run", "--once")
        epic = ws.issues(REPO).get(_state(ws)["specs"][KEY].get("epic") or "")
        if epic and ("ready-to-merge" in epic["labels"] or epic["status"] == "closed"):
            return epic
    raise AssertionError("the change never reached its change merge")


def _parents(ws, ref):
    return _git(ws, "rev-list", "--parents", "-n", "1", ref).split()[1:]


def test_req229_a_live_merge_job_does_not_starve_the_resolution_ticket(
    workspace, monkeypatch, tmp_path
):
    """REQ-229: the develop merge job claims the key of the epic whose change merge waits in its
    queue; while it runs (another ticket's slow merge gate), the ready resolution ticket below
    the epic still starts instead of waiting for the job to end."""
    ws = workspace()
    settings = tmp_path / "machine.toml"
    settings.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 3\n', encoding="utf-8"
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(settings))
    slow = tmp_path / "slow"
    monkeypatch.setenv("FAKE_RESOLVER", "union")
    # once `slow` exists every gate waits until the resolution ticket's agent has started (its
    # prompt, which names the ticket, appears in prompts/), so the merge job of the queue stays
    # alive until the resolution ticket starts; bounded, so a starved ticket fails the assertion
    prompts = ws.root / "prompts"
    wait_for_resolver = (
        f"i=0; while [ $i -lt 300 ] && ! grep -qs 'merge resolver' {prompts}/*.txt; "
        "do sleep 0.2; i=$((i+1)); done"
    )
    _configure(ws, resolver=True, gate=f"[ -f {slow} ] && {{ {wait_for_resolver}; }}; true")
    plain = ws.bd(
        REPO,
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        '{"test": "true"}',
        "-p",
        "0",
    )["id"]
    ws.orch("run", "--once", "--max", "1")  # the plain ticket waits for approval
    _plan(ws)
    _drive_one_member(ws)
    _land_on_develop(ws, "1.1.py", "1.2.py", "2.1.py")
    # the first pass syncs the base into the branch (beads-orch-t0ato), finds the conflict, files
    # the resolution ticket and runs it once; a resolver that leaves the conflict makes that run
    # fail (a resolving one may finish it up to its review, depending on timing), and reopening
    # the ticket makes it ready again for the final pass
    monkeypatch.setenv("FAKE_RESOLVER", "leave")
    ws.orch("run", "--once", "--max", "1")
    monkeypatch.setenv("FAKE_RESOLVER", "union")
    ((tid, ticket),) = _resolution(ws).items()
    assert "awaiting-review" not in ticket["labels"], ticket
    ws.bd(REPO, "update", tid, "--status", "open")
    # the develop queue now holds the plain ticket and the epic, whose change merge waits
    ws.orch("approve", plain)
    ws.bd(REPO, "label", "add", _epic(ws), "ready-to-merge")
    for old in prompts.glob("*.txt"):  # only a resolver prompt written from now on counts
        old.unlink()
    slow.write_text("", encoding="utf-8")
    out = ws.orch("run", "--once")
    lines = out.splitlines()
    starting = next((n for n, x in enumerate(lines) if f"{tid} ({REPO}): starting" in x), None)
    merge_end = next((n for n, x in enumerate(lines) if f"{plain}: merge gate passed" in x), None)
    assert starting is not None and merge_end is not None and starting < merge_end, out


ARCHIVE_NEEDS_FIX = (
    "openspec_archive = \"bash -c 'test -f FIX.md || exit 7; openspec archive {name} --yes'\"\n"
)


def _configure_archive(ws, **kwargs):
    """_configure, plus an archive command that fails unless FIX.md is in the archive worktree."""
    _configure(ws, **kwargs)
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "integration_branches = true\n", "integration_branches = true\n" + ARCHIVE_NEEDS_FIX, 1
        ),
        encoding="utf-8",
    )
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Archive needs the fix", repo="sys")


def _drive_until_archive_fails(ws, rounds=30):
    """Passes until the archive ticket failed once (no FIX.md yet) and waits for a human."""
    for _ in range(rounds):
        ws.orch("run", "--once")
        ticket = _archive_ticket(ws)
        if ticket and "needs-human" in ticket["labels"]:
            return ticket["id"]
    raise AssertionError("the archive did not fail")


def _archive_ticket(ws):
    return next(iter(_titled(ws, "Archive").values()), None)


def _unblock(ws, tid):
    ws.bd(REPO, "label", "remove", tid, "needs-human")


def test_archive_brings_a_base_fix_into_the_change_first(workspace):
    ws = workspace()
    _configure_archive(ws)
    _plan(ws)
    tid = _drive_until_archive_fails(ws)  # its worktree stays, as in a retry after a base fix
    _land_on_develop(ws, "FIX.md")  # the base is fixed after the change branch was finished
    assert not _contains_develop(ws)
    _unblock(ws, tid)
    for _ in range(12):
        ws.orch("run", "--once")
        if ws.issues(REPO)[tid]["status"] == "closed":
            break
    ticket = ws.issues(REPO)[tid]
    assert ticket["status"] == "closed" and "needs-human" not in ticket["labels"]
    assert _contains_develop(ws)
    assert (
        f"Merge branch 'develop' into {BRANCH}"
        in _git(ws, "log", "--format=%s", BRANCH).splitlines()
    )
    tree = _git(ws, "ls-tree", "-r", "--name-only", BRANCH)
    assert "FIX.md" in tree and "-add-json-export/proposal.md" in tree


def test_base_conflict_at_the_archive_files_the_merge_resolve_unit_and_waits(
    workspace, monkeypatch
):
    monkeypatch.setenv("FAKE_RESOLVER", "leave")
    ws = workspace()
    _configure_archive(ws, resolver=True)
    _plan(ws)
    tid = _drive_until_archive_fails(ws)
    branch = _rev(ws, BRANCH)
    _land_on_develop(ws, "1.1.py", "1.2.py", "2.1.py", "FIX.md")  # conflicts with the members
    _unblock(ws, tid)
    for _ in range(6):
        ws.orch("run", "--once")
        if _resolution(ws):
            break
    ((_rid, resolution),) = _resolution(ws).items()
    assert "role:merge-resolve" in resolution["labels"]
    assert _state(ws)["specs"][KEY]["conflict"]
    assert ws.issues(REPO)[tid]["status"] != "closed"
    assert not _contains_develop(ws)
    assert "-add-json-export/proposal.md" not in _git(ws, "ls-tree", "-r", "--name-only", BRANCH)
    assert _rev(ws, BRANCH) == branch


def test_rerun_of_a_member_with_a_kept_worktree_gets_the_moved_base(workspace, tmp_path):
    """beads-orch-v09gp: a member whose gate failed keeps its worktree; when the base moved
    before the rerun, the dispatcher syncs it into the integration branch and the agent's
    checkout starts from it."""
    ok = tmp_path / "gate-ok"
    record = tmp_path / "checkouts.txt"
    ws = workspace()
    _configure(ws, gate=f"test -f {ok}", record_checkout=record)
    # bd stores a bare `true` as a JSON boolean, so the member's gate command "true" is never a
    # metadata string (ADR-0181: no description fallback); the attempt gate must pass by itself.
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            "integration_branches = true\n",
            'integration_branches = true\nattempt_test_command = "true"\n',
            1,
        ),
        encoding="utf-8",
    )
    _plan(ws)
    member = "csaf-toolkit-001.2"
    failed = ""
    for _ in range(6):  # until the merge gate failed; the rerun starts in the same pass
        failed = ws.orch("run", "--once", "--max", "1")
        if "Reproduce with" in failed:
            break
    assert f"{member} (csaf-toolkit): starting" not in failed.split("Reproduce with")[0]
    _land_on_develop(ws, "landed.txt")
    assert not _contains_develop(ws)
    assert [p for p in ws.root.parent.rglob(member) if (p / ".git").exists()]
    start = f"{member} (csaf-toolkit): starting"
    seen = False
    for _ in range(6):  # the rerun of the member, whose worktree still exists
        if start in ws.orch("run", "--once", "--max", "1"):
            seen = True
            break
    if not seen:
        pytest.fail("the member rerun was never dispatched")
    assert _contains_develop(ws)
    assert _git(ws, "show", f"{BRANCH}:landed.txt") == "landed"
    lines = [
        x for x in record.read_text(encoding="utf-8").splitlines() if x.split()[0].endswith(member)
    ]
    assert lines
    assert lines[-1].endswith(" yes"), lines


# ------------------------------------------- beads-orch-t0ato: a base move syncs every open change


def _open_change_b(ws, *, file: str | None = None) -> tuple[str, str]:
    """An open change B with an epic but no member that could run, and its integration branch
    (with `file` committed on it when given). Returns (epic, branch)."""
    branch = "feature/other"
    epic = ws.bd(REPO, "create", "Change B", "-t", "epic")["id"]
    _git(ws, "branch", branch, "develop")
    if file:
        wt = ws.root / "b-wt"
        _git(ws, "worktree", "add", "-q", str(wt), branch)
        (wt / file).write_text("b\n", encoding="utf-8")
        for args in (["add", "."], ["commit", "-qm", "B work"]):
            subprocess.run(
                ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
                cwd=wt,
                check=True,
                capture_output=True,
            )
        _git(ws, "worktree", "remove", "--force", str(wt))
    sf = ws.sys / ".orchestra" / "state.json"
    state = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {}
    state.setdefault("specs", {})[f"{REPO}:openspec/changes/other"] = {
        "integration": True,
        "epic": epic,
        "tickets": {},
        "integration_branch": branch,
    }
    sf.parent.mkdir(exist_ok=True)
    sf.write_text(json.dumps(state), encoding="utf-8")
    return epic, branch


def _merge_change_a_into_develop(ws) -> None:
    """Change A (planned before B's ticket exists, so no tracked beads file is dirty) runs its
    members; its change merge is approved and run."""
    epic = _drive_to_epic(ws)
    if epic["status"] != "closed":
        ws.approve_and_run(epic["id"])
    for _ in range(6):
        if _state(ws)["specs"][KEY].get("change_merge") == "merged":
            ws.orch("run", "--once")  # the sync of the other open changes is at the latest here
            return
        ws.orch("run", "--once")
    raise AssertionError(f"change A never merged: {_state(ws)['specs'][KEY]} {ws.issues(REPO)}")


def _contains(ws, branch):
    return (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", "develop", branch],
            cwd=ws.root / REPO,
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )


def test_a_change_merge_syncs_the_other_open_change_before_any_of_its_members_run(workspace):
    ws = workspace()
    _configure(ws, approval=False)
    _plan(ws)
    _, branch = _open_change_b(ws)
    before = _rev(ws, "develop")
    _merge_change_a_into_develop(ws)
    assert _rev(ws, "develop") != before
    assert _contains(ws, branch)
    console = (ws.sys / ".orchestra" / "console.log").read_text(encoding="utf-8")
    assert f"{KEY.replace('add-json-export', 'other')}: synced develop" in console


def test_a_change_merge_that_conflicts_with_another_open_change_files_the_resolution_ticket(
    workspace, monkeypatch
):
    monkeypatch.setenv("FAKE_RESOLVER", "leave")
    ws = workspace()
    _configure(ws, approval=False, resolver=True)
    # B edits a file that change A's merge brings into develop as well
    _plan(ws)
    _, branch = _open_change_b(ws, file="1.1.py")
    tip = _rev(ws, branch)
    _merge_change_a_into_develop(ws)
    assert not _contains(ws, branch)
    assert _rev(ws, branch) == tip
    assert len(_titled(ws, f"Merge develop into {branch}")) == 1
    assert _state(ws)["specs"][f"{REPO}:openspec/changes/other"]["conflict"]


def _land_on_integration_once(ws, tmp_path, member, path):
    """A FAKE_HOOK file: once, while `member`'s agent runs, the integration branch gets `path`
    with other content than the member's (git plumbing on a temporary index)."""
    marker = tmp_path / "landed-once"
    hook = tmp_path / "hook.py"
    hook.write_text(
        "import os, subprocess\n"
        f"repo, ref, path = {str(ws.root / REPO)!r}, {BRANCH!r}, {path!r}\n"
        f"marker = {str(marker)!r}\n"
        f"if tid == {member!r} and not os.path.exists(marker):\n"
        "    open(marker, 'w').close()\n"
        "    env = {**os.environ, 'GIT_INDEX_FILE': repo + '/.git/orch-test-index',\n"
        "           'GIT_AUTHOR_NAME': 'T', 'GIT_AUTHOR_EMAIL': 't@example.com',\n"
        "           'GIT_COMMITTER_NAME': 'T', 'GIT_COMMITTER_EMAIL': 't@example.com'}\n"
        "    def git(*a, **k):\n"
        "        return subprocess.run(['git', *a], cwd=repo, check=True, text=True,\n"
        "                              capture_output=True, env=env, **k).stdout.strip()\n"
        "    git('read-tree', ref)\n"
        "    blob = git('hash-object', '-w', '--stdin', input='integration\\n')\n"
        "    git('update-index', '--add', '--cacheinfo', '100644,' + blob + ',' + path)\n"
        "    commit = git('commit-tree', git('write-tree'), '-p', ref, '-m', 'Integration side')\n"
        "    git('update-ref', 'refs/heads/' + ref, commit)\n",
        encoding="utf-8",
    )
    desc = ws.issues(REPO)[member]["description"]
    ws.bd(REPO, "update", member, "--description", f"{desc}\nFAKE_HOOK: {hook}")


def test_member_sent_back_for_an_integration_conflict_reruns_in_the_merge(workspace, tmp_path):
    """beads-orch-c3pex.4: a member the merge service sent back for a conflict with its
    integration branch is rerun with that merge in progress and the note in its prompt."""
    heads = tmp_path / "merge-heads.txt"
    ws = workspace()
    _configure(ws, approval=False, record_merge_head=heads)
    _plan(ws)
    out = ""
    while not _titled(ws, "Implement spec task"):  # the plan ticket creates the members
        out += ws.orch("run", "--once", "--max", "1")
    member = sorted(_titled(ws, "Implement spec task"))[0]
    path = f"fake-change-{member}.txt"
    _land_on_integration_once(ws, tmp_path, member, path)
    start = f"{member} (csaf-toolkit): starting"
    for _ in range(12):
        out += ws.orch("run", "--once", "--max", "1")
        if out.count(start) >= 2:
            break
    assert out.count(start) >= 2, out
    assert "rerun deferred" not in out
    findings = _state(ws)["tickets"][f"{REPO}:{member}"]["findings"] or ""
    assert f"Merging {BRANCH} into" in findings
    assert path in findings
    lines = heads.read_text(encoding="utf-8").splitlines()
    mine = [x.split()[1] for x in lines if x.split()[0].endswith(member)]
    assert mine[-1] == _rev(ws, BRANCH), lines
    note = f"A merge of `{BRANCH}` into your branch is in progress with conflicts in: {path}"
    texts = [p.read_text(encoding="utf-8") for p in (ws.root / "prompts").glob("*.txt")]
    assert any(note in t for t in texts)
