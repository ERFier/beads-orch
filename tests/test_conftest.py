"""Tests for the workspace fixture's bd PATH selection."""

from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

import pytest

from tests.conftest import _manifest_binary_hashes, _native_bd_dir, _verify_native_bd

FAKES_BIN = Path(__file__).parent / "fakes" / "bin"

_SYS_MAP = {"Windows": "windows", "Linux": "linux", "Darwin": "darwin"}
_ARCH_MAP = {"AMD64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}


def _platform_native_dir() -> Path | None:
    goos = _SYS_MAP.get(platform.system())
    goarch = _ARCH_MAP.get(platform.machine())
    if goos and goarch:
        candidate = FAKES_BIN / f"{goos}-{goarch}"
        if candidate.is_dir() and os.environ.get("ORCH_TEST_FAKE_BD") != "python":
            return candidate
    return None


def _platform_native_binary() -> tuple[Path, str] | None:
    """Return (binary_path, rel_name) for this platform, or None if no binary is committed."""
    goos = _SYS_MAP.get(platform.system())
    goarch = _ARCH_MAP.get(platform.machine())
    if not (goos and goarch):
        return None
    rel = f"{goos}-{goarch}"
    ext = ".exe" if goos == "windows" else ""
    binary = FAKES_BIN / rel / f"bd{ext}"
    if not binary.exists():
        return None
    return binary, f"{rel}/bd{ext}"


def test_native_bd_resolves_into_fakes_bin(workspace):
    """shutil.which('bd') resolves inside tests/fakes/bin/ when the native binary is available."""
    if _platform_native_dir() is None:
        pytest.skip("No native bd binary for this platform, or ORCH_TEST_FAKE_BD=python")
    workspace()
    bd_path = shutil.which("bd")
    assert bd_path is not None
    assert Path(bd_path).resolve().is_relative_to(FAKES_BIN.resolve()), (
        f"Expected bd in {FAKES_BIN}, got {bd_path}"
    )


def test_python_fallback_bd_resolves_outside_fakes_bin(workspace, monkeypatch):
    """With ORCH_TEST_FAKE_BD=python, bd resolves to the per-test launcher dir, not fakes/bin."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
    workspace()
    bd_path = shutil.which("bd")
    assert bd_path is not None
    assert not Path(bd_path).resolve().is_relative_to(FAKES_BIN.resolve()), (
        f"Expected bd NOT in {FAKES_BIN} on Python fallback, got {bd_path}"
    )


def test_manifest_binary_hashes_nonexistent(tmp_path):
    """_manifest_binary_hashes returns None when the manifest file does not exist."""
    assert _manifest_binary_hashes(tmp_path / "nonexistent.sha256") is None


def test_manifest_binary_hashes_valid(tmp_path):
    """_manifest_binary_hashes returns a dict mapping each rel path to its sha256."""
    manifest = tmp_path / "SOURCE.sha256"
    manifest.write_text(
        "source abc123\n"
        "go_version go1.27.1\n"
        "binary windows-amd64/bd.exe aaa111\n"
        "binary linux-amd64/bd bbb222\n",
        encoding="utf-8",
    )
    assert _manifest_binary_hashes(manifest) == {
        "windows-amd64/bd.exe": "aaa111",
        "linux-amd64/bd": "bbb222",
    }


def test_verify_native_bd_happy_path():
    """_verify_native_bd returns True for the committed binary and real SOURCE.sha256."""
    info = _platform_native_binary()
    if info is None:
        pytest.skip("No native bd binary committed for this platform")
    binary, rel_name = info
    assert _verify_native_bd(binary, rel_name, FAKES_BIN / "SOURCE.sha256")


def test_verify_native_bd_altered_bytes(tmp_path):
    """_verify_native_bd returns False when the binary has been altered."""
    info = _platform_native_binary()
    if info is None:
        pytest.skip("No native bd binary committed for this platform")
    binary, rel_name = info
    altered = tmp_path / binary.name
    altered.write_bytes(binary.read_bytes() + b"\x00")
    assert not _verify_native_bd(altered, rel_name, FAKES_BIN / "SOURCE.sha256")


def test_verify_native_bd_missing_entry(tmp_path):
    """_verify_native_bd returns False when the manifest has no entry for rel_name."""
    dummy = tmp_path / "bd"
    dummy.write_bytes(b"fake binary content")
    manifest = tmp_path / "SOURCE.sha256"
    manifest.write_text("binary other-goos/bd somesha256value\n", encoding="utf-8")
    assert not _verify_native_bd(dummy, "missing-goos-goarch/bd", manifest)


def test_verify_native_bd_unreadable_manifest(tmp_path):
    """_verify_native_bd returns False when the manifest path does not exist."""
    dummy = tmp_path / "bd"
    dummy.write_bytes(b"fake binary content")
    assert not _verify_native_bd(dummy, "any-goos-goarch/bd", tmp_path / "nonexistent.sha256")


# ---------------------------------------------------------------------------
# REQ-4 security test cases — R-1 regression guard
# (a) byte-flip → falls back to Python fake (native never executed)
# (b) unchanged tree → native binary selected
# (c) manifest entry deleted → falls back to Python fake
# plus unreadable-manifest edge path and fallback-suite-still-runs
# ---------------------------------------------------------------------------


def test_req4_byte_flip_falls_back(tmp_path):
    """REQ-4(a): one tampered byte in the native binary → _verify_native_bd returns False."""
    if os.environ.get("ORCH_TEST_FAKE_BD") == "python":
        pytest.skip("ORCH_TEST_FAKE_BD=python")
    info = _platform_native_binary()
    if info is None:
        pytest.skip("No native bd binary committed for this platform")
    binary, rel_name = info
    tampered = tmp_path / binary.name
    tampered.write_bytes(binary.read_bytes() + b"\x00")
    assert not _verify_native_bd(tampered, rel_name, FAKES_BIN / "SOURCE.sha256")


def test_req4_unchanged_tree_selects_native():
    """REQ-4(b): pristine tree → _verify_native_bd True and _native_bd_dir() returns native dir."""
    if os.environ.get("ORCH_TEST_FAKE_BD") == "python":
        pytest.skip("ORCH_TEST_FAKE_BD=python")
    info = _platform_native_binary()
    if info is None:
        pytest.skip("No native bd binary committed for this platform")
    binary, rel_name = info
    assert _verify_native_bd(binary, rel_name, FAKES_BIN / "SOURCE.sha256")
    native_dir = _native_bd_dir()
    assert native_dir is not None
    assert native_dir == binary.parent


def test_req4_missing_manifest_entry_falls_back(tmp_path):
    """REQ-4(c): platform's 'binary …' line deleted from manifest → _verify_native_bd False."""
    if os.environ.get("ORCH_TEST_FAKE_BD") == "python":
        pytest.skip("ORCH_TEST_FAKE_BD=python")
    info = _platform_native_binary()
    if info is None:
        pytest.skip("No native bd binary committed for this platform")
    binary, rel_name = info
    real_manifest = FAKES_BIN / "SOURCE.sha256"
    lines = real_manifest.read_text(encoding="utf-8").splitlines()
    filtered = [
        line
        for line in lines
        if not (
            len(line.split()) == 3 and line.split()[0] == "binary" and line.split()[1] == rel_name
        )
    ]
    tmp_manifest = tmp_path / "SOURCE.sha256"
    tmp_manifest.write_text("\n".join(filtered) + "\n", encoding="utf-8")
    assert not _verify_native_bd(binary, rel_name, tmp_manifest)


def test_req4_unreadable_manifest_falls_back(tmp_path):
    """REQ-4 edge: unreadable/missing manifest → _verify_native_bd returns False."""
    if os.environ.get("ORCH_TEST_FAKE_BD") == "python":
        pytest.skip("ORCH_TEST_FAKE_BD=python")
    info = _platform_native_binary()
    if info is None:
        pytest.skip("No native bd binary committed for this platform")
    binary, rel_name = info
    assert not _verify_native_bd(binary, rel_name, tmp_path / "does-not-exist.sha256")


def test_req4_fallback_suite_still_runs(workspace, monkeypatch):
    """REQ-4: forced Python fallback → bd resolves to per-test launcher dir, not fakes/bin."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
    workspace()
    bd_path = shutil.which("bd")
    assert bd_path is not None
    assert not Path(bd_path).resolve().is_relative_to(FAKES_BIN.resolve()), (
        f"Expected bd NOT in {FAKES_BIN} on forced Python fallback, got {bd_path}"
    )
