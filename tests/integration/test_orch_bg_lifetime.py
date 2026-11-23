"""A background orch started by the e2e helper must not outlive a SIGKILLed pytest worker."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.conftest import PROC_DEADLINE

pytestmark = [
    pytest.mark.skipif(sys.platform != "linux", reason="needs /proc and SIGKILL semantics"),
    pytest.mark.component("dispatch"),
]

ROOT = Path(__file__).resolve().parents[2]


def _pid_gone(pid):
    """True once pid no longer exists or is only a zombie."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "Z"
    except (FileNotFoundError, ProcessLookupError):
        return True


def _wait_gone(pid, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not _pid_gone(pid):
        time.sleep(0.1)
    return _pid_gone(pid)


def _start_worker(code, *args):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "src")])}
    return subprocess.Popen(
        [sys.executable, "-c", code, *map(str, args)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )


def _stop(worker, child_pid):
    if worker.poll() is None:
        worker.kill()
    worker.wait()
    worker.stdout.close()
    if child_pid is not None and not _pid_gone(child_pid):
        try:
            os.kill(child_pid, signal.SIGKILL)
        except ProcessLookupError:  # it exited between the check and the kill
            pass


def test_no_orphan_orch_run_after_worker_sigkill(tmp_path):
    """A hard-killed pytest worker (SIGKILL, no finally) must not leave 'orch run' polling."""
    stub = tmp_path / "stub"
    (stub / "beads_orch").mkdir(parents=True)
    (stub / "beads_orch" / "__init__.py").write_text("")
    (stub / "beads_orch" / "__main__.py").write_text("import time\ntime.sleep(600)\n")
    code = (
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "from types import SimpleNamespace\n"
        "from tests.e2e.test_flow import _start_orch_bg\n"
        "os.environ['PYTHONPATH'] = sys.argv[2]\n"
        "p = _start_orch_bg(SimpleNamespace(sys=Path(sys.argv[1])), 'run')\n"
        "print(p.pid, flush=True)\n"
        "time.sleep(600)\n"
    )
    worker = _start_worker(code, tmp_path, stub)
    child_pid = None
    try:
        child_pid = int(worker.stdout.readline())
        time.sleep(1)  # let the child start
        assert not _pid_gone(child_pid), "background orch exited on its own"
        worker.kill()
        worker.wait(timeout=PROC_DEADLINE)
        assert _wait_gone(child_pid), "background orch outlived its SIGKILLed worker"
    finally:
        _stop(worker, child_pid)


def test_child_ends_itself_when_worker_died_before_arming(tmp_path):
    """PR_SET_PDEATHSIG is not retroactive: a child orphaned before it arms the signal ends
    itself because its parent is no longer the worker."""
    release = tmp_path / "release"
    child_code = (
        "import sys, time\\n"
        "from pathlib import Path\\n"
        "from tests.conftest import _die_with_parent\\n"
        "while not Path(sys.argv[2]).exists():\\n"
        "    time.sleep(0.05)\\n"
        "_die_with_parent(int(sys.argv[1]))\\n"
        "time.sleep(600)\\n"
    )
    code = (
        "import os, subprocess, sys, time\n"
        f"c = subprocess.Popen([sys.executable, '-c', \"{child_code}\", str(os.getpid()), "
        "sys.argv[1]])\n"
        "print(c.pid, flush=True)\n"
        "time.sleep(600)\n"
    )
    worker = _start_worker(code, release)
    child_pid = None
    try:
        child_pid = int(worker.stdout.readline())
        worker.kill()
        worker.wait(timeout=PROC_DEADLINE)
        assert not _pid_gone(child_pid), "child must still wait for the release"
        release.write_text("")  # the child now arms PDEATHSIG as an orphan
        assert _wait_gone(child_pid), "orphaned child did not end itself"
    finally:
        _stop(worker, child_pid)


def test_no_orphan_after_worker_sigkill_via_run_with_deadline(tmp_path):
    """A test's orch child started by run_with_deadline must not outlive a SIGKILLed worker."""
    stub = tmp_path / "stub"
    (stub / "beads_orch").mkdir(parents=True)
    (stub / "beads_orch" / "__init__.py").write_text("")
    pidfile = tmp_path / "child.pid"
    (stub / "beads_orch" / "__main__.py").write_text(
        f"import os, time\nopen({str(pidfile)!r}, 'w').write(str(os.getpid()))\ntime.sleep(600)\n"
    )
    code = (
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "from tests.conftest import run_with_deadline\n"
        "env = {**os.environ, 'PYTHONPATH': sys.argv[2]}\n"
        "run_with_deadline([sys.executable, '-m', 'beads_orch'], timeout=300, what='stub',"
        " cwd=Path(sys.argv[1]), env=env)\n"
    )
    worker = _start_worker(code, tmp_path, stub)
    child_pid = None
    try:
        for _ in range(300):  # the stub writes its pid once it runs
            if pidfile.exists() and pidfile.read_text():
                break
            time.sleep(0.1)
        child_pid = int(pidfile.read_text())
        assert not _pid_gone(child_pid), "stub exited on its own"
        worker.kill()
        worker.wait(timeout=PROC_DEADLINE)
        assert _wait_gone(child_pid), "run_with_deadline child outlived its SIGKILLed worker"
    finally:
        _stop(worker, child_pid)
