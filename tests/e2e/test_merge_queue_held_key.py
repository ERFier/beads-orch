"""beads-orch-0gvgo end to end: a live member merge job does not keep the base merge waiting.

Offline: the real `orch run --once` runs against the fake `bd` and the fake agent in a temporary
git repo, with two parallel slots. The member merge into the integration branch is held open by a
`reference-transaction` hook of the test repo (orch's own update-ref of that branch runs it; the
fast-forward of the base branch's checkout runs no hook). While it is held, the hook waits until
the base branch moved. The unrelated base unit's agent starts only after the hook took hold, so
its merge job can only be offered while the member merge job is live. The order of the lines in
the test's own log shows it, never a duration.
"""

from __future__ import annotations

import stat
import sys

import pytest

from tests.e2e.test_openspec import add_change, git

pytestmark = pytest.mark.component("git")

REPO = "csaf-toolkit"
BRANCH = "feature/add-json-export"

AGENT = """\
import os, sys, time
if os.environ.get("ORCH_TICKET") == {base!r}:
    deadline = time.monotonic() + 120
    while not os.path.exists({held!r}) and time.monotonic() < deadline:
        time.sleep(0.05)
os.execvp("agent", ["agent", *sys.argv[1:]])
"""

# Holds the first move (not the creation) of the integration branch, that is the first member
# merge job, until of the integration branch until the base branch moved (deadline 90 s as
# a guard against a hang, never an assertion).
HOOK = """\
#!/bin/sh
[ "$1" = prepared ] || exit 0
grep -v "^0* " | grep -q " refs/heads/{branch}$" || exit 0
[ -e {held} ] && exit 0
here=$(git rev-parse develop)
: > {held}
echo member-held >> {log}
n=0
while [ "$n" -lt 1800 ]; do
  now=$(git rev-parse develop)
  if [ "$now" != "$here" ]; then echo base-moved >> {log}; break; fi
  n=$((n + 1)); sleep 0.05
done
echo member-released >> {log}
"""


def test_base_merge_runs_while_a_member_merge_holds_the_integration_branch(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    add_change(ws)
    base = ws.bd(
        REPO, "create", "Update readme (base)", "-t", "docs", "-l", "role:arch",
        "--metadata", '{"test": "true"}',
    )["id"]  # fmt: skip
    held, log = tmp_path / "held", tmp_path / "order.log"
    script = tmp_path / "wrap_agent.py"
    script.write_text(AGENT.format(base=base, held=str(held)), encoding="utf-8")
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8").replace(
        'require_approval = true\ntest_command = "true"',
        'require_approval = false\nintegration_branches = true\ntest_command = "true"',
        1,
    )
    for tool in ("fake", "qwen"):
        old = f'[tools.{tool}]\ncmd = ["agent", "-p", "{{prompt}}"]'
        assert old in text
        text = text.replace(
            old, f'[tools.{tool}]\ncmd = ["{sys.executable}", "{script}", "-p", "{{prompt}}"]'
        )
    toml.write_text(text, encoding="utf-8")
    git(ws, "sys", "add", ".")
    git(ws, "sys", "commit", "-qm", "Configure")
    machine = tmp_path / "machine.toml"
    machine.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 2\nmax_gates = 2\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    hook = ws.root / REPO / ".git" / "hooks" / "reference-transaction"
    hook.write_text(HOOK.format(branch=BRANCH, held=held, log=log), encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    ws.orch("plan", "--repo", REPO, "--change", "add-json-export")

    for _ in range(4):
        ws.orch("run", "--once")
        if held.exists():
            break

    order = log.read_text(encoding="utf-8").split()
    assert order[:3] == ["member-held", "base-moved", "member-released"], order
    assert ws.issues(REPO)[base]["status"] == "closed"
