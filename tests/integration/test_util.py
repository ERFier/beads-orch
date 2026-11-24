"""Unit tests for util.resolve() and its integration with util.sh."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import uuid

import pytest

from beads_orch.platform import util
from tests.conftest import PROC_DEADLINE

pytestmark = pytest.mark.component("foundation")

# ---------------------------------------------------------------------------
# resolve() — bare name present on PATH
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# resolve() — cmd[0] already contains a path separator
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# resolve() — missing program raises FileNotFoundError
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Windows only: .cmd shim resolved by bare name
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="PATHEXT/.cmd shims are Windows-only")
def test_resolve_cmd_shim_on_windows(tmp_path):
    # Create a minimal .cmd file in a temp directory.
    shim = tmp_path / "orch_test_shim.cmd"
    shim.write_text("@echo off\n")

    # Prepend tmp_path to PATH so shutil.which finds it.
    original_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(tmp_path) + os.pathsep + original_path
    try:
        resolved = util.resolve(["orch_test_shim"])
        assert resolved[0].lower().endswith("orch_test_shim.cmd")
    finally:
        os.environ["PATH"] = original_path


# ---------------------------------------------------------------------------
# sh() integration: resolve is called before subprocess.run
# ---------------------------------------------------------------------------


def test_sh_resolves_bare_name(tmp_path):
    # Create a tiny executable script in a temp dir.
    if sys.platform == "win32":
        script = tmp_path / "orch_echo_test.cmd"
        script.write_text("@echo off\necho hello\n")
        bare = "orch_echo_test"
    else:
        script = tmp_path / "orch_echo_test"
        script.write_text("#!/bin/sh\necho hello\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        bare = "orch_echo_test"

    original_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(tmp_path) + os.pathsep + original_path
    try:
        result = util.sh([bare], cwd=str(tmp_path))
        assert result.returncode == 0
    finally:
        os.environ["PATH"] = original_path


# ---------------------------------------------------------------------------
# resolve() — altsep (forward slash) treated as a path separator (REQ-5)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Static security check: shell=True must not appear in production code (REQ-5)
# ---------------------------------------------------------------------------


def test_sh_scrub_changes_child_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "venv"))
    monkeypatch.setenv("ORCH_CONFIG", "c")
    cmd = [sys.executable, "-c", "import os,json;print(json.dumps(dict(os.environ)))"]
    import json

    plain = json.loads(util.sh(cmd, cwd=tmp_path).stdout)
    assert plain["VIRTUAL_ENV"] and plain["ORCH_CONFIG"] == "c"
    scrubbed = json.loads(
        util.sh(cmd, cwd=tmp_path, scrub=tmp_path / "bin", extra_env={"ORCH_DB": "x"}).stdout
    )
    assert "VIRTUAL_ENV" not in scrubbed and "ORCH_CONFIG" not in scrubbed
    assert scrubbed["ORCH_DB"] == "x"
    assert scrubbed["PATH"].startswith(str(tmp_path / "bin"))


# ------------------------------------------------------------------ leftover scan (REQ-22)


@pytest.mark.skipif(sys.platform == "win32", reason="process groups and /proc are POSIX only")
def test_end_leftovers_without_proc_only_kills_the_group(tmp_path, capsys):
    p = subprocess.Popen(["sleep", "600"], start_new_session=True)
    assert util.end_leftovers(p, "no-such-run", "t-1", tmp_path / "missing") == []
    assert p.wait(timeout=PROC_DEADLINE) != 0
    assert util.end_leftovers(p, "no-such-run", "t-1", tmp_path) == []  # group already gone
    assert "leftover" not in capsys.readouterr().out  # nothing left: nothing logged


def test_sh_without_run_id_has_no_leftover_scan(tmp_path):
    r = util.sh([sys.executable, "-c", "pass"], cwd=tmp_path, group=True)
    assert r.leftovers == []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc is Linux only")
def test_sh_reports_leftovers_on_timeout_and_exit(tmp_path):
    rid = f"r-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    spawn = (
        "import subprocess,sys;"
        "subprocess.Popen(['sleep','600'],start_new_session=True,"
        "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)"
    )
    r = util.sh(
        [sys.executable, "-c", spawn],
        cwd=tmp_path,
        group=True,
        extra_env={"ORCH_RUN_ID": f"{rid}-1"},
        run_id=f"{rid}-1",
        label="t-1",
    )
    assert [c for _, c in r.leftovers] == ["sleep 600"]
    with pytest.raises(subprocess.TimeoutExpired) as ei:
        util.sh(
            [sys.executable, "-c", spawn + ";import time;time.sleep(600)"],
            cwd=tmp_path,
            group=True,
            timeout=4,  # generous: the child must have spawned before it expires
            extra_env={"ORCH_RUN_ID": f"{rid}-2"},
            run_id=f"{rid}-2",
            label="t-1",
        )
    assert [c for _, c in ei.value.leftovers] == ["sleep 600"]
