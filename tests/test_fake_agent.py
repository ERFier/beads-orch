"""The fake agent's session flags (--session-id / --resume)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

FAKE = str(Path(__file__).parent / "fakes" / "agent")
STORE = Path(tempfile.gettempdir()) / "orch-fake-sessions"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "ORCH_TICKET": "t-1", "ORCH_DB": "db"}
    return subprocess.run(
        [sys.executable, FAKE, *args], env=env, capture_output=True, text=True, check=False
    )


def sid() -> str:
    return "test-" + uuid.uuid4().hex


def test_session_id_stores_prompt():
    s = sid()
    try:
        r = run("-p", "mystery role\nmore", "--session-id", s)
        assert r.returncode == 1 and "UNHANDLED: mystery role" in r.stdout
        assert (STORE / s).read_text(encoding="utf-8") == "mystery role\nmore"
    finally:
        (STORE / s).unlink(missing_ok=True)


def test_resume_reloads_stored_prompt():
    s = sid()
    try:
        run("-p", "mystery role\nmore", "--session-id", s)
        r = run("-p", "continue", "--resume", s)
        assert "UNHANDLED: mystery role" in r.stdout
    finally:
        (STORE / s).unlink(missing_ok=True)


def test_resume_unknown_session():
    s = sid()
    r = run("--resume", s, "-p", "continue")
    assert r.returncode == 1
    assert f"fake agent: unknown session {s}" in r.stderr


def test_no_flags_writes_nothing():
    s = sid()
    r = run("-p", "mystery role")
    assert r.returncode == 1
    assert not (STORE / s).exists()
    assert not any(STORE.glob("*")) or all(p.name != s for p in STORE.iterdir())
