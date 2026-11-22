"""beads-orch-sm5bo.8: a merge whose gate rule narrowed the gate is admitted on the rule's own
estimate while a full merge gate holds every `max_gates` slot (ADR-0046, beads-orch-sm5bo.5/.6).

The real `orch run` with the real admission manager, the fake `bd` and the fake agent. The merge
queue runs one merge job per repo, so the full merge gate (repo csaf-pipeline) holds the one
slot (`max_gates = 1`) and blocks on a file; the docs merge (repo csaf-toolkit) can only be
admitted without a slot. The docs rule's command waits until the full gate has started and then
releases it, so the pass finishes only if the docs gate was admitted while the slot was taken.
The order of events decides, never a duration.
"""

from __future__ import annotations

import json
import re

import pytest

from beads_orch.core.admission import rule_work
from beads_orch.platform import journal

TOOLKIT = "csaf-toolkit"
PIPELINE = "csaf-pipeline"

# The full merge gate: announces itself, then waits (deadline 60 s against a hang) for the
# release.
FULL = """\
echo $$ >> "$RUNS/started"
n=0
while [ ! -e "$RUNS/release" ] && [ "$n" -lt 1200 ]; do n=$((n + 1)); sleep 0.05; done
[ -e "$RUNS/release" ]
"""

# The docs rule's gate: waits for the full gate to hold its slot, then lets it go.
DOCS = """\
n=0
while [ ! -s "$RUNS/started" ] && [ "$n" -lt 1200 ]; do n=$((n + 1)); sleep 0.05; done
[ -s "$RUNS/started" ] || exit 1
: > "$RUNS/release"
"""


def _configure(ws, tmp_path, monkeypatch, *, light: bool) -> tuple[str, str]:
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "full.sh").write_text(FULL, encoding="utf-8")
    (runs / "docs.sh").write_text(DOCS, encoding="utf-8")
    monkeypatch.setenv("RUNS", str(runs))
    full, docs = f"bash {runs}/full.sh", f"bash {runs}/docs.sh"
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    toolkit = 'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"'
    pipeline = 'base_branch = "develop"\nrequire_approval = true\ntest_command = "true"\n\n[tools'
    assert toolkit in text and pipeline in text
    text = text.replace(
        toolkit,
        f'require_approval = true\ntest_command = {json.dumps(full)}\nadr_dir = "docs/adr"',
        1,
    )
    text = text.replace(
        pipeline,
        f'base_branch = "develop"\nrequire_approval = false\ntest_command = {json.dumps(full)}\n\n[tools',
        1,
    )
    text += (
        f'\n[[repos.{TOOLKIT}.gate_rules]]\nname = "docs"\npaths = ["README"]\n'
        f'stages = ["base"]\ncommand = {json.dumps(docs)}\n' + ("light = true\n" if light else "")
    )
    path.write_text(text, encoding="utf-8")
    machine = tmp_path / "machine.toml"
    machine.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 3\nmax_gates = 1\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    return full, docs


def _seed(ws, repo, stage, admission, *, cpu_s, duration_s, peak_rss_mb):
    """One measured gate line of earlier runs (the journal schema of beads-orch-sm5bo.5)."""
    line = {
        "v": 1,
        "type": "gate",
        "ticket": "earlier",
        "repo": repo,
        "stage": stage,
        "rerun_of": None,
        "command": "x",
        "start": "2026-01-01T00:00:00+00:00",
        "end": "2026-01-01T00:00:01+00:00",
        "duration_s": duration_s,
        "outcome": "passed",
        "flaky": False,
        "scope": "standalone",
        "peak_rss_mb": peak_rss_mb,
        "cpu_s": cpu_s,
    }
    if admission:
        line |= {"rules": ["docs"], "admission": admission}
    path = ws.sys / ".orchestra" / journal.FILE_NAME
    path.parent.mkdir(exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")


def _flow(ws, runs_cmds, *, seed_docs: bool):
    full, docs = runs_cmds
    if seed_docs:  # the docs rule's own small history
        _seed(ws, TOOLKIT, "merge", rule_work("merge", ("docs",), docs),
              cpu_s=0.1, duration_s=1.0, peak_rss_mb=10)  # fmt: skip
    # full merge gates measured heavy: more than one core, 900 MB
    _seed(ws, PIPELINE, "merge", None, cpu_s=4.0, duration_s=2.0, peak_rss_mb=900)
    # the docs ticket waits for approval, so its merge starts after the full gate's ticket exists
    docs_id = ws.bd(
        TOOLKIT, "create", "Update readme", "-t", "task", "-l", "role:impl-simple",
        "-d", "TEST: true\nFAKE_NO_CHANGE",
    )["id"]  # fmt: skip
    for _ in range(6):
        ws.orch("run", "--once")
        if ws.orch("pending").strip():
            break
    full_id = ws.bd(
        PIPELINE, "create", "Plain one", "-t", "task", "-l", "role:impl-simple", "-d", "TEST: true"
    )["id"]
    assert ws.approve_all()
    for _ in range(12):
        ws.orch("run", "--once", timeout=300)
        if (
            ws.issues(TOOLKIT)[docs_id]["status"] == "closed"
            and ws.issues(PIPELINE)[full_id]["status"] == "closed"
        ):
            break
    else:
        raise AssertionError("tickets not merged")
    lines = journal.read(ws.sys / ".orchestra" / journal.FILE_NAME)
    merges = {
        x["ticket"]: x
        for x in lines
        if x.get("type") == "gate" and x.get("stage") == "merge" and x["ticket"] != "earlier"
    }
    return docs_id, full_id, merges


@pytest.mark.req("REQ-749")
def test_gate_rules_docs_admission_uses_rule_estimate_while_full_gates_hold_slots(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    cmds = _configure(ws, tmp_path, monkeypatch, light=False)
    docs_id, full_id, merges = _flow(ws, cmds, seed_docs=True)

    assert (tmp_path / "runs" / "release").exists()  # the docs gate ran while the full one held
    rule_line, full_line = merges[docs_id], merges[full_id]
    assert rule_line["rules"] == ["docs"]
    assert re.fullmatch(r"merge:rule:[0-9a-f]{16}", rule_line["admission"])
    assert rule_line["est_source"] == "history"
    assert 0 < rule_line["est_cores"] < 1 and rule_line["est_mem_mb"] < 512
    # the full merge gate keeps its historic line: no rule key, no rule estimate
    assert "rules" not in full_line and full_line["scope"] == "full"
    assert not {"admission", "est_source", "est_cores", "est_mem_mb"} & set(full_line)


@pytest.mark.req("REQ-749")
def test_gate_rules_docs_admission_declared_light_without_history_skips_the_slot(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    cmds = _configure(ws, tmp_path, monkeypatch, light=True)
    docs_id, full_id, merges = _flow(ws, cmds, seed_docs=False)

    assert (tmp_path / "runs" / "release").exists()
    rule_line = merges[docs_id]
    assert rule_line["admission"].startswith("merge:rule:")
    assert rule_line["est_source"] == "declared-light"
    assert 0 < rule_line["est_cores"] < 1
    assert "admission" not in merges[full_id]
