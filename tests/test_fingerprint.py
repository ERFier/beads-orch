"""install_fingerprint: stat and metadata only, named parts."""

from __future__ import annotations

import importlib.metadata
import json
import os
import time

import pytest

from beads_orch import agents
from beads_orch.agents import install_fingerprint

EDITABLE = json.dumps({"url": "file:///x", "dir_info": {"editable": True}})


class FakeDist:
    def __init__(self, direct_url=None, version="1.0"):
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
    d.mkdir()
    (d / "a.py").write_text("x = 1\n")
    (d / "sub").mkdir()
    (d / "sub" / "b.txt").write_text("b")
    return d


def touch(path, delta=5_000_000_000):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + delta))


def parts(fp):
    return [name for name, _ in fp]


def test_direct_url_change(pkg):
    a = install_fingerprint(FakeDist("{}"), pkg)
    b = install_fingerprint(FakeDist('{"url": "other"}'), pkg)
    assert a != b
    assert parts(a) == ["version", "location", "direct_url", "files"]


def test_missing_direct_url_text(pkg):
    fp = install_fingerprint(FakeDist(None), pkg)
    assert dict(fp)["direct_url"] == ""
    assert "files" in parts(fp)


def test_touch_changes_non_editable_only(pkg):
    non_editable = install_fingerprint(FakeDist("{}"), pkg)
    editable = install_fingerprint(FakeDist(EDITABLE), pkg)
    assert parts(editable) == ["version", "location", "direct_url"]
    touch(pkg / "a.py")
    assert install_fingerprint(FakeDist("{}"), pkg) != non_editable
    assert install_fingerprint(FakeDist(EDITABLE), pkg) == editable


def test_non_editable_flag_false_and_invalid_json(pkg):
    for text in ('{"dir_info": {"editable": false}}', "not json", "[]"):
        assert "files" in parts(install_fingerprint(FakeDist(text), pkg))


def test_no_distribution(pkg, monkeypatch):
    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "distribution", missing)
    fp = install_fingerprint(pkg_dir=pkg)
    assert parts(fp) == ["files"]
    touch(pkg / "sub" / "b.txt")
    assert install_fingerprint(pkg_dir=pkg) != fp


def test_pycache_ignored(pkg):
    before = install_fingerprint(FakeDist("{}"), pkg)
    (pkg / "__pycache__").mkdir()
    (pkg / "__pycache__" / "x.pyc").write_bytes(b"\0")
    (pkg / "sub" / "y.pyc").write_bytes(b"\0")
    assert install_fingerprint(FakeDist("{}"), pkg) == before


def test_files_are_relative_posix_sorted(pkg):
    files = agents._package_files(pkg)
    assert [f[0] for f in files] == ["a.py", "sub/b.txt"]
    assert files[0][1] == len("x = 1\n")


def test_broken_and_directory_symlinks_skipped(pkg):
    (pkg / "link").symlink_to(pkg / "missing")
    (pkg / "dirlink").symlink_to(pkg / "sub")
    assert [f[0] for f in agents._package_files(pkg)] == ["a.py", "sub/b.txt"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs mkfifo")
def test_non_regular_file_skipped(pkg):
    os.mkfifo(pkg / "fifo")
    assert [f[0] for f in agents._package_files(pkg)] == ["a.py", "sub/b.txt"]


def test_hashable_and_stable(pkg):
    a = install_fingerprint(FakeDist("{}"), pkg)
    assert hash(a) == hash(install_fingerprint(FakeDist("{}"), pkg))
    assert a == install_fingerprint(FakeDist("{}"), pkg)


def test_own_package_is_fast():
    best = float("inf")
    for _ in range(3):
        t0 = time.perf_counter()
        install_fingerprint()
        best = min(best, time.perf_counter() - t0)
    assert best < 0.05
