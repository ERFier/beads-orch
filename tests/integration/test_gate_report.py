"""Gate JUnit reports (ADR-0028 Decisions 2 and 4): ORCH_GATE_REPORT and the journal summary."""

from __future__ import annotations

import os
import subprocess

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.app.gitops import C
from beads_orch.platform import journal

pytestmark = pytest.mark.component("gate")

JUNIT = (
    '<testsuite name="s" tests="2" failures="0" errors="0" skipped="0" time="0.5">'
    '<testcase classname="a" name="t1" time="0.2"/>'
    '<testcase classname="a" name="t2" time="0.3"/></testsuite>'
)


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("one\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-qm", "init")
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    monkeypatch.setattr(C, "wt_root", tmp_path / "wt", raising=False)
    monkeypatch.delenv("ORCH_GATE_REPORT", raising=False)
    logs, lines = [], []
    monkeypatch.setattr(gates, "log", lambda m, *a, **k: logs.append(m))
    monkeypatch.setattr(gate_adapter, "log", lambda m, *a, **k: logs.append(m))
    monkeypatch.setattr(gates, "journal_gate", lambda **f: lines.append(f))
    return repo, logs, lines, tmp_path


def merge_gate(repo, cmd):
    C.repos["db"]["test_command"] = cmd
    return gates.run_gate("db", {"id": "t1"}, str(repo), merge=True, changed_base="develop")


def report_logs(logs):
    return [m for m in logs if "gate report:" in m]


@pytest.mark.req("REQ-172")
def test_valid_report_adds_tests_to_the_journal_line(env):
    repo, logs, lines, _ = env
    assert merge_gate(repo, f"echo '{JUNIT}' > $ORCH_GATE_REPORT/r.xml") == (True, "", "code")
    assert len(lines) == 1 and isinstance(lines[0]["tests"], dict)
    assert report_logs(logs) == []


def test_no_report_files_log_once_and_no_tests(env):
    repo, logs, lines, _ = env
    assert merge_gate(repo, "true")[0]
    assert lines[0]["tests"] is None
    assert report_logs(logs) == ["t1: gate report: no JUnit files"]


@pytest.mark.req("REQ-172")
def test_truncated_report_does_not_change_a_passing_gate(env):
    repo, logs, lines, _ = env
    assert merge_gate(repo, "echo '<testsuite><testcase' > $ORCH_GATE_REPORT/r.xml")[0]
    assert lines[0]["tests"] is None and lines[0]["outcome"] == "passed"
    assert len(report_logs(logs)) == 1


@pytest.mark.req("REQ-172")
def test_summary_failure_never_changes_the_verdict(env, monkeypatch):
    repo, logs, lines, _ = env

    def boom(_d):
        raise RuntimeError("parser bug")

    monkeypatch.setattr(journal, "junit_summary", boom)
    assert merge_gate(repo, "true") == (True, "", "code")
    assert lines[0]["tests"] is None and lines[0]["outcome"] == "passed"
    assert report_logs(logs) == ["t1: gate report: failed"]
    assert merge_gate(repo, "false")[0] is False


@pytest.mark.req("REQ-172")
def test_attempt_gate_and_rerun_have_no_report_dir(env):
    repo, _, lines, tmp_path = env
    out = tmp_path / "out"
    out.mkdir()
    C.repos["db"]["gate_rerun"] = f'echo "rerun:${{ORCH_GATE_REPORT-unset}}" >> {out}/env'
    cmd = f'echo "first:${{ORCH_GATE_REPORT-unset}}" >> {out}/env; false'
    C.repos["db"]["test_command"] = cmd
    assert gates.run_gate("db", {"id": "a", "description": f"TEST: {cmd}"}, str(repo))
    cmd = f'echo "merge:${{ORCH_GATE_REPORT-unset}}" >> {out}/env; false'
    merge_gate(repo, cmd)  # each rerun passes: flaky, still no report variable
    got = (out / "env").read_text().splitlines()
    assert got[0] == "first:unset" and got[1] == "rerun:unset"
    assert got[2].startswith("merge:") and got[2] != "merge:unset"
    assert got[3] == "rerun:unset"
    assert [x["tests"] for x in lines] == [None] * len(lines)


@pytest.mark.req("REQ-172")
def test_report_dir_is_outside_the_worktree_and_removed(env):
    repo, _, _, tmp_path = env
    out = tmp_path / "dir"
    merge_gate(repo, f'echo "$ORCH_GATE_REPORT" > {out}')
    d = out.read_text().strip()
    assert d and not d.startswith(str(repo)) and "orch-gate-report-" in d
    # ADR-0042: inside the gate's per-run dir under temp_root, removed with it.
    run_dir = os.path.dirname(d)
    assert os.path.dirname(run_dir) == str(gate_adapter.run_root())
    assert not os.path.exists(run_dir)


def test_release_gate_journals_tests(env):
    repo, logs, lines, _ = env
    C.repos["db"]["test_command"] = f"echo '{JUNIT}' > $ORCH_GATE_REPORT/r.xml"
    ok, why, _ = gates.release_gate("db", repo, "rel")
    assert ok and not why
    assert lines[0]["stage"] == "release" and isinstance(lines[0]["tests"], dict)
    assert report_logs(logs) == []


def test_release_gate_without_report_and_with_parser_failure(env, monkeypatch):
    repo, logs, lines, _ = env
    C.repos["db"]["test_command"] = "true"
    assert gates.release_gate("db", repo, "rel")[0]
    assert lines[0]["tests"] is None
    assert report_logs(logs) == ["rel: gate report: no JUnit files"]

    def boom(_d):
        raise RuntimeError("x")

    monkeypatch.setattr(journal, "junit_summary", boom)
    assert gates.release_gate("db", repo, "rel")[0]
    assert lines[1]["tests"] is None and lines[1]["outcome"] == "passed"
    assert report_logs(logs)[-1] == "rel: gate report: failed"


FAILS = (
    '<testsuite name="s" tests="10" failures="10">'
    + "".join(
        f'<testcase classname="a" name="t{i}"><failure message="x"/></testcase>' for i in range(10)
    )
    + "</testsuite>"
)
PASSES = (
    '<testsuite name="s" tests="1" failures="0"><testcase classname="a" name="t1"/></testsuite>'
)


@pytest.mark.req("REQ-172")
def test_req172_a_failures_in_report_do_not_fail_a_passing_gate(env):
    repo, logs, lines, _ = env
    assert merge_gate(repo, f"echo '{FAILS}' > $ORCH_GATE_REPORT/r.xml") == (True, "", "code")
    assert lines[0]["outcome"] == "passed" and isinstance(lines[0]["tests"], dict)


@pytest.mark.req("REQ-172")
def test_req172_a_passes_in_report_do_not_rescue_a_failing_gate(env):
    repo, _, lines, _ = env
    ok, _why, _cls = merge_gate(repo, f"echo '{PASSES}' > $ORCH_GATE_REPORT/r.xml; exit 1")
    assert ok is False
    assert lines[0]["outcome"] != "passed"


@pytest.mark.req("REQ-172")
def test_req172_c_symlink_inside_report_dir_is_removed_not_followed(env):
    repo, logs, _, tmp_path = env
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "file").write_text("x")
    out = tmp_path / "dir"
    merge_gate(repo, f'echo "$ORCH_GATE_REPORT" > {out}; ln -s {keep}/ $ORCH_GATE_REPORT/link')
    assert not os.path.exists(out.read_text().strip())
    assert (keep / "file").read_text() == "x"
    assert not [m for m in logs if "gate report directory not removed" in m]


@pytest.mark.req("REQ-172")
def test_req172_c_report_dir_replaced_by_symlink_is_not_followed(env):
    repo, logs, _, tmp_path = env
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "file").write_text("x")
    out = tmp_path / "dir"
    try:
        assert merge_gate(
            repo,
            f'echo "$ORCH_GATE_REPORT" > {out}; rm -rf "$ORCH_GATE_REPORT"; ln -s {keep} "$ORCH_GATE_REPORT"',
        )[0]
        assert (keep / "file").read_text() == "x"
        assert len([m for m in logs if "gate report directory not removed" in m]) == 1
    finally:
        link = out.read_text().strip()
        if os.path.islink(link):
            os.unlink(link)


@pytest.mark.req("REQ-172")
def test_req172_d_truncated_report_one_line_and_valid_report_has_tests(env):
    repo, logs, lines, _ = env
    merge_gate(repo, "echo '<testsuite><testcase' > $ORCH_GATE_REPORT/r.xml")
    assert len(report_logs(logs)) == 1 and report_logs(logs)[0].startswith("t1: gate report: ")
    assert lines[0]["tests"] is None
    merge_gate(repo, f"echo '{JUNIT}' > $ORCH_GATE_REPORT/r.xml")
    assert isinstance(lines[1]["tests"], dict)
    assert len(report_logs(logs)) == 1
