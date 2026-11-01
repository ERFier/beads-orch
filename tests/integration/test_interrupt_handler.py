"""The SIGINT handler of loop.run does no buffered I/O (a print there can hit 'reentrant call')."""

from __future__ import annotations

import signal
import subprocess
import sys
import textwrap

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX SIGINT")

# Runs loop.run with the preflight replaced by a tight log loop, so the signal arrives while the
# main thread is inside print/flush; the first interrupt must only be logged and exit 0 follows.
SCRIPT = textwrap.dedent(
    """
    import pathlib, sys, time, types
    from beads_orch import loop, util
    loop.C = types.SimpleNamespace(data=pathlib.Path(sys.argv[1]))
    loop.log = util.log

    def spam(_c):
        print("ready", flush=True)
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            util.log("x" * 200)
        raise SystemExit(0)

    import beads_orch.preflight as pf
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


GONE_SCRIPT = SCRIPT.replace(
    "import pathlib, sys, time, types",
    "import pathlib, signal, sys, time, types",
).replace(
    "loop.log = util.log",
    "loop.log = util.log\n"
    "signal.signal(signal.SIGPIPE, signal.SIG_IGN)  # as cli.main does for `orch run`\n"
    "util.guard_console()",
)


def test_interrupt_with_vanished_console_still_stops_gracefully(tmp_path):
    """`orch run | tee` loses tee on Ctrl-C: the stop line goes to orch's own console log."""
    p = subprocess.Popen(
        [sys.executable, "-c", GONE_SCRIPT, str(tmp_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert p.stdout.readline().strip() == "ready"
    p.stdout.close()  # the reader is gone
    p.send_signal(signal.SIGINT)
    err = p.stderr.read()
    p.wait(timeout=60)
    assert "Traceback" not in err, err
    assert p.returncode == 0, err
    assert "] stopping\n" in (tmp_path / "console.log").read_text(encoding="utf-8")
