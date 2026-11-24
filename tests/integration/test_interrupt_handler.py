"""The SIGINT handler of loop.run does no buffered I/O (a print there can hit 'reentrant call')."""

from __future__ import annotations

import signal
import subprocess
import sys
import textwrap

import pytest

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX SIGINT"),
    pytest.mark.component("dispatch"),
]

# Runs loop.run with the preflight replaced by a tight log loop, so the signal arrives while the
# main thread is inside print/flush; the first interrupt must only be logged and exit 0 follows.
SCRIPT = textwrap.dedent(
    """
    import importlib, pathlib, sys, time, types
    from beads_orch.app.loop import run as loop
    from beads_orch.platform import util
    _c = types.SimpleNamespace(data=pathlib.Path(sys.argv[1]), raw={})
    for _n in ("common", "order", "housekeeping", "recovery", "merges", "jobs", "run"):
        _m = importlib.import_module("beads_orch.app.loop." + _n)
        for _k, _v in (("C", _c), ("log", util.log)):
            if hasattr(_m, _k):
                setattr(_m, _k, _v)

    def spam(_c):
        print("ready", flush=True)
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            util.log("x" * 200)
        raise SystemExit(0)

    import beads_orch.app.preflight as pf
    pf.check = spam
    loop.run()
    """
)


@pytest.mark.parametrize("attempt", range(5))
def test_interrupt_while_logging_stops_cleanly(tmp_path, attempt):
    p = subprocess.Popen(
        [sys.executable, "-c", SCRIPT, str(tmp_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert p.stdout.readline().strip() == "ready"
    p.send_signal(signal.SIGINT)
    out, err = p.communicate(timeout=60)
    assert "Traceback" not in err and "reentrant" not in err, err
    assert "] stopping\n" in out
    assert p.returncode == 0, err
