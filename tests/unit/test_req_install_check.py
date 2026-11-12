"""REQ-19: the install check around agent runs (offline, fakes only)."""

from __future__ import annotations

import builtins
import json
import os
import pathlib
from pathlib import Path

import pytest

import beads_orch
from beads_orch.adapters import agents as adapters_agents
from beads_orch.adapters.agents import install_fingerprint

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


def test_req19_a_own_package_under_50_ms(monkeypatch):
    """REQ-19 (a)'s 50 ms budget, shown by what makes it fast, not by a CPU-time limit.

    One call on the own package does one stat per package file, at most one `os.walk`, opens
    nothing and hashes nothing; a few hundred stats cost far less than 50 ms. The full-walk
    path is forced (no installed distribution, whatever the environment) because it is the
    worst case the budget is about; an editable install returns metadata only.
    """
    monkeypatch.setattr(
        adapters_agents.importlib.metadata,
        "distribution",
        lambda n: (_ for _ in ()).throw(adapters_agents.importlib.metadata.PackageNotFoundError(n)),
    )
    root = Path(beads_orch.__file__).parent
    expected = sum(
        1
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
    )
    stats, opens, walks = [], [], []
    real_stat, real_open, real_walk = pathlib.Path.stat, builtins.open, os.walk
    monkeypatch.setattr(
        pathlib.Path, "stat", lambda self, *a, **kw: stats.append(self) or real_stat(self, *a, **kw)
    )
    monkeypatch.setattr(
        builtins, "open", lambda f, *a, **kw: opens.append(f) or real_open(f, *a, **kw)
    )
    monkeypatch.setattr(os, "walk", lambda *a, **kw: walks.append(a) or real_walk(*a, **kw))
    install_fingerprint(pkg_dir=root)
    pkg_stats = [p for p in stats if str(p).startswith(str(root))]
    assert len(pkg_stats) == expected
    assert expected < 500
    assert len(walks) == 1
    assert not [f for f in opens if str(f).startswith(str(root))]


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
        adapters_agents.importlib.metadata,
        "distribution",
        lambda n: (_ for _ in ()).throw(adapters_agents.importlib.metadata.PackageNotFoundError(n)),
    )
    assert dict(install_fingerprint(pkg_dir=pkg))["files"]


# ---------------------------------------------------------------- (b)/(c) flow

PLUGIN = """
import os
from beads_orch.adapters import agents as _adapter_agents
from beads_orch.app import agents
from beads_orch.platform.hooks import on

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
_adapter_agents.install_fingerprint = _wrapped


@on("needs_human")
def _nh(db, tid, why):
    with open(os.environ["NH_LOG"], "a", encoding="utf-8") as f:
        f.write(f"{db} {tid} {why}\\n")
"""

HOOK = """
from pathlib import Path
Path("agent-ran.txt").write_text("x")
"""
