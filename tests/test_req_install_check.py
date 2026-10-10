"""REQ-19: the install check around agent runs (offline, fakes only)."""

from __future__ import annotations

import builtins
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

from beads_orch import agents
from beads_orch.agents import install_fingerprint

EDITABLE = json.dumps({"url": "file:///x", "dir_info": {"editable": True}})


class FakeDist:
    def __init__(self, direct_url="{}", version="1.0"):
        self.version = version
        self.direct_url = direct_url

    def locate_file(self, name):
        return "/site-packages/" + name

    def read_text(self, name):
        assert name == "direct_url.json"
        return self.direct_url


@pytest.fixture
def pkg(tmp_path):
    d = tmp_path / "beads_orch"
    (d / "sub").mkdir(parents=True)
    (d / "a.py").write_text("x = 1\n")
    (d / "sub" / "b.txt").write_text("b")
    return d


def _touch(path, delta=5_000_000_000):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + delta))


# ---------------------------------------------------------------- (a) unit


def test_req19_a_direct_url_change(pkg):
    assert install_fingerprint(FakeDist("{}"), pkg) != install_fingerprint(
        FakeDist('{"url": "x"}'), pkg
    )


def test_req19_a_version_change(pkg):
    assert install_fingerprint(FakeDist(version="1"), pkg) != install_fingerprint(
        FakeDist(version="2"), pkg
    )


def test_req19_a_touched_file_non_editable_differs(pkg):
    before = install_fingerprint(FakeDist("{}"), pkg)
    _touch(pkg / "a.py")
    assert install_fingerprint(FakeDist("{}"), pkg) != before


def test_req19_a_touched_file_editable_equal(pkg):
    before = install_fingerprint(FakeDist(EDITABLE), pkg)
    _touch(pkg / "a.py")
    assert install_fingerprint(FakeDist(EDITABLE), pkg) == before


def test_req19_a_resized_file_differs(pkg):
    before = install_fingerprint(FakeDist("{}"), pkg)
    st = (pkg / "a.py").stat()
    (pkg / "a.py").write_text("x = 12345\n")
    os.utime(pkg / "a.py", ns=(st.st_atime_ns, st.st_mtime_ns))
    assert install_fingerprint(FakeDist("{}"), pkg) != before


def test_req19_a_added_file_differs_without_distribution(pkg, monkeypatch):
    import importlib.metadata as md

    def missing(name):
        raise md.PackageNotFoundError(name)

    monkeypatch.setattr(md, "distribution", missing)
    before = install_fingerprint(pkg_dir=pkg)
    (pkg / "new.py").write_text("")
    assert install_fingerprint(pkg_dir=pkg) != before


def test_req19_a_own_package_under_50_ms():
    best = float("inf")
    for _ in range(5):
        t0 = time.perf_counter()
        install_fingerprint()
        best = min(best, time.perf_counter() - t0)
    assert best < 0.05


def test_req19_a_never_reads_package_file_content(pkg, monkeypatch):
    real_open = builtins.open
    real_read_bytes = pathlib.Path.read_bytes
    real_read_text = pathlib.Path.read_text
    real_path_open = pathlib.Path.open
    root = str(pkg)

    def under(p):
        return isinstance(p, (str, os.PathLike)) and os.fspath(p).startswith(root)

    def guard(real):
        def inner(self_or_path, *a, **kw):
            if under(self_or_path):
                raise AssertionError(f"package file content read: {self_or_path}")
            return real(self_or_path, *a, **kw)

        return inner

    monkeypatch.setattr(builtins, "open", guard(real_open))
    monkeypatch.setattr(pathlib.Path, "read_bytes", guard(real_read_bytes))
    monkeypatch.setattr(pathlib.Path, "read_text", guard(real_read_text))
    monkeypatch.setattr(pathlib.Path, "open", guard(real_path_open))
    assert dict(install_fingerprint(FakeDist("{}"), pkg))["files"]
    assert "files" not in dict(install_fingerprint(FakeDist(EDITABLE), pkg))
    monkeypatch.setattr(
        agents.importlib.metadata,
        "distribution",
        lambda n: (_ for _ in ()).throw(agents.importlib.metadata.PackageNotFoundError(n)),
    )
    assert dict(install_fingerprint(pkg_dir=pkg))["files"]


# ---------------------------------------------------------------- (b)/(c) flow

PLUGIN = """
import os
from beads_orch import agents
from beads_orch.hooks import on

_real = agents.install_fingerprint
_calls = [0]


def _wrapped(*a, **kw):
    _calls[0] += 1
    fp = _real(*a, **kw)
    if _calls[0] % 2 == 0:
        mode = os.environ["FP_MODE"]
        if mode == "raise":
            raise FileNotFoundError("gone")
        if mode == "files":
            return tuple(p for p in fp if p[0] != "files") + (("files", (("x", 1, 2),)),)
        return (*fp, ("version", "changed"))
    return fp


agents.install_fingerprint = _wrapped


@on("needs_human")
def _nh(db, tid, why):
    with open(os.environ["NH_LOG"], "a", encoding="utf-8") as f:
        f.write(f"{db} {tid} {why}\\n")
"""

HOOK = """
from pathlib import Path
Path("agent-ran.txt").write_text("x")
"""


def _setup(workspace, monkeypatch, tmp_path, mode):
    monkeypatch.setenv("FP_MODE", mode)
    monkeypatch.setenv("NH_LOG", str(tmp_path / "nh.log"))
    ws = workspace(plugin_files=["plugins/fp.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "fp.py").write_text(PLUGIN)
    hook = tmp_path / "hook.py"
    hook.write_text(HOOK)
    tids = [
        ws.bd(
            "csaf-toolkit",
            "create",
            title,
            "-t",
            "task",
            "-l",
            "role:impl-simple",
            "-d",
            f"TEST: true\nFAKE_HOOK: {hook}",
            "-p",
            prio,
        )["id"]
        for title, prio in (("First", "1"), ("Second", "2"))
    ]
    return ws, tids


def _assert_stopped(ws, tids, tmp_path, out, rc, part):
    first, second = tids
    assert rc == 0, out
    assert "Traceback" not in out
    assert f"installation changed during run of {first}" in out
    issues = ws.issues("csaf-toolkit")
    assert issues[first]["status"] == "open"
    assert "needs-human" in issues[first]["labels"]
    # result not processed: no review ticket, nothing closed, no attempt counted
    assert not any(x["title"].startswith("Review") for x in issues.values())
    assert all(x["status"] == "open" for x in issues.values())
    state = ws.sys / ".orchestra" / "state.json"
    if state.exists():
        st = json.loads(state.read_text()).get("tickets", {}).get(f"csaf-toolkit:{first}")
        assert st is None or st.get("attempts", 0) == 0
    # the worktree is kept
    assert (ws.root / ".orch-worktrees" / "csaf-toolkit" / first).is_dir()
    # needs_human event names the ticket and the changed part
    nh = (tmp_path / "nh.log").read_text(encoding="utf-8")
    assert f"csaf-toolkit {first} " in nh and part in nh
    # the loop stops after that ticket
    assert f"{second} (csaf-toolkit): starting" not in out
    assert "needs-human" not in issues[second]["labels"]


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
