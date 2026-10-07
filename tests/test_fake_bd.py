"""Freshness and parity tests for the fake-bd Go binaries.

Freshness: fails when the Go source has changed but the committed binaries/manifest
were not rebuilt with python tests/fakes/bd-go/build.py.

Parity: proves the native binary behaves identically to the Python reference fake.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_BD_GO = Path(__file__).parent / "fakes" / "bd-go"
_BIN = Path(__file__).parent / "fakes" / "bin"
_MANIFEST = _BIN / "SOURCE.sha256"
_FAKES = Path(__file__).parent / "fakes"
_BUILD_COMMAND = "python tests/fakes/bd-go/build.py"
_PARITY_PREFIX = "proj"


def _source_hash() -> str:
    """SHA-256 over go.mod and all *.go files, sorted by relative path, LF-normalised."""
    sources = sorted(
        [_BD_GO / "go.mod"] + list(_BD_GO.glob("*.go")),
        key=lambda p: str(p.relative_to(_BD_GO)),
    )
    h = hashlib.sha256()
    for path in sources:
        h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _manifest_source_hash() -> str:
    """Parse and return the 'source' hash from SOURCE.sha256."""
    for line in _MANIFEST.read_text(encoding="utf-8").splitlines():
        if line.startswith("source "):
            return line.split()[1]
    raise ValueError(f"No 'source' line found in {_MANIFEST}")


def _assert_fresh(computed: str, recorded: str) -> None:
    assert computed == recorded, (
        "Go source has changed but fake-bd binaries were not rebuilt.\n"
        f"  recorded hash: {recorded}\n"
        f"  computed hash: {computed}\n"
        f"Run: {_BUILD_COMMAND}"
    )


def test_source_hash_matches_manifest() -> None:
    """The committed binaries match the current Go source."""
    _assert_fresh(_source_hash(), _manifest_source_hash())


def test_stale_manifest_message_names_build_command() -> None:
    """A hash mismatch produces a failure message that names the build command."""
    with pytest.raises(AssertionError) as exc_info:
        _assert_fresh("a" * 64, "b" * 64)
    assert _BUILD_COMMAND in str(exc_info.value)


# ── parity helpers ────────────────────────────────────────────────────────────


def _native_bd_exe() -> Path | None:
    """Return the platform-native bd binary path, or None if not present."""
    sys_map = {"Windows": "windows", "Linux": "linux", "Darwin": "darwin"}
    arch_map = {"AMD64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
    goos = sys_map.get(platform.system())
    goarch = arch_map.get(platform.machine())
    if not goos or not goarch:
        return None
    ext = ".exe" if goos == "windows" else ""
    candidate = _BIN / f"{goos}-{goarch}" / f"bd{ext}"
    return candidate if candidate.is_file() else None


def _run_sequence(bd_cmd: list, beads_dir: Path) -> list[tuple[int, Any]]:
    """Run the standard parity command sequence; return (exit_code, parsed_stdout) per step.

    The sequence covers: create (with/without --parent), equal priorities, a non-ASCII title,
    update --status, close, label add/remove, dep add (with/without --type), remember,
    memories, ready, list, and show of a missing id.
    """
    env = os.environ | {"BEADS_DIR": str(beads_dir)}
    p = _PARITY_PREFIX
    commands: list[list[str]] = [
        ["create", "Alpha", "-p", "2"],
        ["create", "Beta", "-p", "2"],
        ["create", "Gamma", "-p", "2"],
        ["create", "Café ☕", "-p", "1"],  # non-ASCII title, priority 1
        ["create", "Child", "--parent", f"{p}-001"],  # child of Alpha
        ["update", f"{p}-001", "--status", "in_progress"],
        ["close", f"{p}-002"],
        ["label", "add", f"{p}-003", "urgent"],
        ["label", "remove", f"{p}-003", "urgent"],
        ["dep", "add", f"{p}-003", f"{p}-001"],  # without --type (defaults to blocks)
        ["dep", "add", f"{p}-003", f"{p}-004", "--type", "relates"],
        ["remember", "my-note", "--key", "note1"],
        ["memories"],
        ["ready"],
        ["list"],
        ["show", f"{p}-999"],  # missing id
    ]
    results = []
    for args in commands:
        r = subprocess.run(
            [*bd_cmd, *args],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        raw = r.stdout.strip()
        parsed: Any = None
        if raw:
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = raw
        results.append((r.returncode, parsed))
    return results


def _db_snapshot(beads_dir: Path) -> tuple[dict, list[str]]:
    """Return (parsed db.json, insertion-order key list of 'i')."""
    db = json.loads((beads_dir / "db.json").read_text(encoding="utf-8"))
    return db, list(db["i"].keys())


# ── parity tests ──────────────────────────────────────────────────────────────


class TestFakeBdParity:
    """Prove the native Go binary behaves identically to the Python reference fake."""

    @pytest.fixture
    def fakes(self):
        """Return (py_cmd, native_cmd); skip when no native binary is present."""
        native = _native_bd_exe()
        if native is None:
            pytest.skip("no native bd binary for this platform")
        return [sys.executable, str(_FAKES / "bd")], [str(native)]

    @pytest.fixture
    def beads_dirs(self, tmp_path):
        """Two fresh BEADS_DIR paths that both resolve to prefix _PARITY_PREFIX."""
        py_dir = tmp_path / "py" / _PARITY_PREFIX / ".beads"
        go_dir = tmp_path / "go" / _PARITY_PREFIX / ".beads"
        py_dir.mkdir(parents=True)
        go_dir.mkdir(parents=True)
        return py_dir, go_dir

    def test_full_sequence_parity(self, beads_dirs, fakes):
        """Same command sequence on both fakes yields equal exit codes, outputs, and db.json."""
        py_dir, go_dir = beads_dirs
        py_cmd, go_cmd = fakes

        py_results = _run_sequence(py_cmd, py_dir)
        go_results = _run_sequence(go_cmd, go_dir)

        for step, (py_step, go_step) in enumerate(zip(py_results, go_results, strict=True)):
            assert py_step[0] == go_step[0], (
                f"step {step}: exit code mismatch: py={py_step[0]}, go={go_step[0]}"
            )
            assert py_step[1] == go_step[1], (
                f"step {step}: stdout mismatch:\n  py={py_step[1]!r}\n  go={go_step[1]!r}"
            )

        py_db, py_order = _db_snapshot(py_dir)
        go_db, go_order = _db_snapshot(go_dir)

        assert py_order == go_order, f"issue key order: py={py_order!r}, go={go_order!r}"
        assert py_db == go_db, f"db.json mismatch:\n  py={py_db!r}\n  go={go_db!r}"

    def test_show_missing_exits_1(self, fakes, tmp_path):
        """bd show <missing-id> exits 1 on both fakes."""
        py_cmd, go_cmd = fakes
        p = _PARITY_PREFIX
        for label, cmd in [("py", py_cmd), ("go", go_cmd)]:
            bd_dir = tmp_path / label / p / ".beads"
            bd_dir.mkdir(parents=True)
            env = os.environ | {"BEADS_DIR": str(bd_dir)}
            r = subprocess.run([*cmd, "show", f"{p}-999"], env=env, capture_output=True)
            assert r.returncode == 1, f"{label}: expected exit 1, got {r.returncode}"

    def test_equal_priority_insertion_order(self, fakes, tmp_path):
        """A, B, C with equal priority -> ready and list return A, B, C on both fakes."""
        py_cmd, go_cmd = fakes
        p = _PARITY_PREFIX
        for label, cmd in [("py", py_cmd), ("go", go_cmd)]:
            bd_dir = tmp_path / label / p / ".beads"
            bd_dir.mkdir(parents=True)
            env = os.environ | {"BEADS_DIR": str(bd_dir)}
            for title in ["A", "B", "C"]:
                subprocess.run([*cmd, "create", title, "-p", "2"], env=env, capture_output=True)
            ready_r = subprocess.run(
                [*cmd, "ready"], env=env, capture_output=True, text=True, encoding="utf-8"
            )
            list_r = subprocess.run(
                [*cmd, "list"], env=env, capture_output=True, text=True, encoding="utf-8"
            )
            expected = [f"{p}-001", f"{p}-002", f"{p}-003"]
            ready_ids = [i["id"] for i in json.loads(ready_r.stdout)]
            list_ids = [i["id"] for i in json.loads(list_r.stdout)]
            assert ready_ids == expected, f"{label} ready order: {ready_ids!r}"
            assert list_ids == expected, f"{label} list order: {list_ids!r}"


# ── fixture selection tests ───────────────────────────────────────────────────


class TestWorkspaceFixtureSelection:
    """Prove the workspace fixture selects the native fake on PATH and falls back to Python.

    Design Decision 4: if tests/fakes/bin/<goos>-<goarch>/ has the binary and ORCH_TEST_FAKE_BD
    is not 'python', PATH is <per-test launcher dir> : <native bin dir> : <original PATH>.
    Otherwise the Python bd launcher is installed in the per-test launcher dir.
    """

    def test_native_bd_resolves_into_bin_dir(self, workspace, tmp_path):
        """On a supported platform, which("bd") resolves into tests/fakes/bin/ and bd create runs.

        Skipped when no committed binary exists for this platform, or when ORCH_TEST_FAKE_BD=python
        forces the fallback (the user opted out of native behaviour for this run).
        """
        if _native_bd_exe() is None or os.environ.get("ORCH_TEST_FAKE_BD") == "python":
            pytest.skip(
                "no native bd binary for this platform or ORCH_TEST_FAKE_BD forces fallback"
            )
        workspace()

        resolved = shutil.which("bd")
        assert resolved is not None, "bd not found on PATH after workspace setup"
        assert Path(resolved).resolve().is_relative_to(_BIN.resolve()), (
            f"expected bd under {_BIN}, got {resolved!r}"
        )

        # Verify the binary actually runs (covers "Binary shared across tests" scenario).
        beads_dir = tmp_path / "nd" / "proj" / ".beads"
        beads_dir.mkdir(parents=True)
        r = subprocess.run(
            ["bd", "create", "Test", "-p", "2"],
            env=os.environ | {"BEADS_DIR": str(beads_dir)},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert r.returncode == 0, f"native bd create failed: {r.stderr}"

    def test_forced_fallback_resolves_to_launcher_dir(self, workspace, monkeypatch, tmp_path):
        """With ORCH_TEST_FAKE_BD=python, which("bd") resolves to the per-test launcher dir.

        The Python launcher must not be inside tests/fakes/bin/, and bd create must succeed,
        proving both the resolution and the runnable Python fallback (spec scenario: Forced fallback).
        """
        monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
        workspace()

        resolved = shutil.which("bd")
        assert resolved is not None, "bd not found on PATH with ORCH_TEST_FAKE_BD=python"
        resolved_path = Path(resolved).resolve()
        assert resolved_path.is_relative_to(tmp_path.resolve()), (
            f"expected bd under {tmp_path}, got {resolved!r}"
        )
        assert not resolved_path.is_relative_to(_BIN.resolve()), (
            f"bd resolved into {_BIN!r} despite ORCH_TEST_FAKE_BD=python"
        )

        beads_dir = tmp_path / "fb" / "proj" / ".beads"
        beads_dir.mkdir(parents=True)
        r = subprocess.run(
            ["bd", "create", "Test", "-p", "2"],
            env=os.environ | {"BEADS_DIR": str(beads_dir)},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert r.returncode == 0, f"Python fallback bd create failed: {r.stderr}"
