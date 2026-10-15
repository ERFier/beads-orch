"""REQ-19: the install check around agent runs (offline, fakes only)."""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests.unit.test_req_install_check import _assert_stopped, _setup


@pytest.fixture
def pkg(tmp_path):
    d = tmp_path / "beads_orch"
    (d / "sub").mkdir(parents=True)
    (d / "a.py").write_text("x = 1\n")
    (d / "sub" / "b.txt").write_text("b")
    return d


# ---------------------------------------------------------------- (a) unit


# ---------------------------------------------------------------- (b)/(c) flow


@pytest.mark.parametrize(("mode", "part"), [("change", "version"), ("files", "files")])
def test_req19_b_changed_install_after_run(workspace, monkeypatch, tmp_path, mode, part):
    ws, tids = _setup(workspace, monkeypatch, tmp_path, mode)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    out = r.stdout + r.stderr
    assert f"{tids[0]} (csaf-toolkit): starting" in out
    _assert_stopped(ws, tids, tmp_path, out, r.returncode, part)


def test_req19_c_second_fingerprint_raises_file_not_found(workspace, monkeypatch, tmp_path):
    ws, tids = _setup(workspace, monkeypatch, tmp_path, "raise")
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    out = r.stdout + r.stderr
    assert "FileNotFoundError" in out  # named in the detail, not as a traceback
    _assert_stopped(ws, tids, tmp_path, out, r.returncode, "FileNotFoundError")
