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
import subprocess
from pathlib import Path
from typing import Any

import pytest

_BD_GO = Path(__file__).parents[1] / "fakes" / "bd-go"
_BIN = Path(__file__).parents[1] / "fakes" / "bin"
_MANIFEST = _BIN / "SOURCE.sha256"
_FAKES = Path(__file__).parents[1] / "fakes"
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


def _check_binary_hashes(bin_dir: Path, manifest_text: str) -> None:
    """Verify each `binary` line's SHA-256 against the file on disk."""
    for line in manifest_text.splitlines():
        if not line.startswith("binary "):
            continue
        parts = line.split()
        rel_path, expected_hex = parts[1], parts[2]
        bin_file = bin_dir / Path(rel_path)
        if not bin_file.exists():
            raise AssertionError(f"Binary file missing: {rel_path}\nRun: {_BUILD_COMMAND}")
        actual_hex = hashlib.sha256(bin_file.read_bytes()).hexdigest()
        assert actual_hex == expected_hex, (
            f"Binary hash mismatch for {rel_path}.\n"
            f"  recorded: {expected_hex}\n"
            f"  computed: {actual_hex}\n"
            f"Run: {_BUILD_COMMAND}"
        )


def _check_go_version(manifest_text: str, go_mod_text: str) -> None:
    """Assert the manifest's recorded Go version equals go.mod's toolchain version."""
    manifest_version = None
    for line in manifest_text.splitlines():
        if line.startswith("go_version "):
            manifest_version = line.split()[1]
            break
    if manifest_version is None:
        raise ValueError("No 'go_version' line found in manifest")

    toolchain_version = None
    for line in go_mod_text.splitlines():
        if line.startswith("toolchain "):
            toolchain_version = line.split()[1]
            break
    if toolchain_version is None:
        raise ValueError("No 'toolchain' line found in go.mod")

    assert manifest_version == toolchain_version, (
        f"Go version mismatch: manifest says {manifest_version!r}"
        f" but go.mod toolchain says {toolchain_version!r}.\n"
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


def test_binary_hashes_match_manifest() -> None:
    """Every committed binary matches the per-binary SHA-256 in SOURCE.sha256."""
    _check_binary_hashes(_BIN, _MANIFEST.read_text(encoding="utf-8"))


def test_go_version_matches_go_mod() -> None:
    """The manifest's go_version equals the toolchain line in tests/fakes/bd-go/go.mod."""
    _check_go_version(
        _MANIFEST.read_text(encoding="utf-8"),
        (_BD_GO / "go.mod").read_text(encoding="utf-8"),
    )


def test_binary_hash_mismatch_names_build_command(tmp_path: Path) -> None:
    """A flipped byte in a binary triggers a failure that names the build command."""
    rel_path = "linux-amd64/bd"
    dst = tmp_path / rel_path
    dst.parent.mkdir(parents=True)
    original = (_BIN / rel_path).read_bytes()
    dst.write_bytes(bytes([original[0] ^ 0xFF]) + original[1:])

    # Use only the single manifest line for this binary so the check hits it.
    manifest_text = _MANIFEST.read_text(encoding="utf-8")
    single_line = next(
        line for line in manifest_text.splitlines() if line.startswith(f"binary {rel_path} ")
    )
    with pytest.raises(AssertionError) as exc_info:
        _check_binary_hashes(tmp_path, single_line)
    assert _BUILD_COMMAND in str(exc_info.value)


def test_binary_missing_names_build_command(tmp_path: Path) -> None:
    """A binary line whose file is absent fails clearly and names the build command."""
    manifest_text = f"binary linux-amd64/bd {'a' * 64}\n"
    with pytest.raises(AssertionError) as exc_info:
        _check_binary_hashes(tmp_path, manifest_text)
    assert _BUILD_COMMAND in str(exc_info.value)


def test_go_version_mismatch_names_build_command() -> None:
    """A go_version mismatch between manifest and go.mod fails naming the build command."""
    with pytest.raises(AssertionError) as exc_info:
        _check_go_version("go_version go1.99.0\n", "toolchain go1.27.1\n")
    assert _BUILD_COMMAND in str(exc_info.value)


def test_go_version_missing_in_manifest_raises() -> None:
    """A manifest with no go_version line raises ValueError."""
    with pytest.raises(ValueError, match="go_version"):
        _check_go_version("source aabbcc\n", "toolchain go1.27.1\n")


def test_toolchain_missing_in_go_mod_raises() -> None:
    """A go.mod with no toolchain line raises ValueError."""
    with pytest.raises(ValueError, match="toolchain"):
        _check_go_version("go_version go1.27.1\n", "go 1.27\n")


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
    memories, ready, list, assignee/claim/reopen, list --all/--label-any, and show of a
    missing id, close with open children, supersede, list --label, and two notes
    appends followed by an empty append (a no-op) and show.
    """
    env = os.environ | {"BEADS_DIR": str(beads_dir)}
    p = _PARITY_PREFIX
    commands: list[list[str]] = [
        ["create", "Alpha", "-p", "2"],
        ["create", "Beta", "-p", "2"],
        ["create", "Gamma", "-p", "2"],
        ["create", "Café ☕", "-p", "1"],  # non-ASCII title, priority 1
        ["create", "Child", "--parent", f"{p}-001"],  # child of Alpha
        ["close", f"{p}-001"],  # refused while child is open
        ["close", f"{p}-001.1"],
        ["close", f"{p}-001"],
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
        ["update", f"{p}-001", "--assignee", "alice"],
        ["update", f"{p}-001", "--assignee", ""],
        ["update", f"{p}-001", "--claim"],
        ["update", f"{p}-001"],  # no --status: status stays unchanged
        ["show", f"{p}-001"],
        ["reopen", f"{p}-002"],  # closed above
        ["reopen", f"{p}-999"],  # missing id
        ["close", f"{p}-002"],
        ["label", "add", f"{p}-004", "urgent"],
        ["list", "--all"],
        ["list", "--label-any", "urgent,other"],
        ["list", "--all", "--label-any", "urgent"],
        ["list", "--label", "urgent"],
        ["list", "--all", "--label", "urgent", "--label-any", "urgent,other"],
        ["supersede", f"{p}-003", "--with", f"{p}-004"],
        ["show", f"{p}-003"],
        ["supersede", f"{p}-999", "--with", f"{p}-004"],
        ["supersede", f"{p}-004", "--with", f"{p}-999"],
        ["supersede", f"{p}-004"],
        ["show", f"{p}-999"],  # missing id
        ["update", f"{p}-001", "--append-notes", "first"],
        ["update", f"{p}-001", "--append-notes", "second line"],
        ["update", f"{p}-001", "--append-notes", ""],  # no-op
        ["show", f"{p}-001"],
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


# ── python fake functional tests ──────────────────────────────────────────────


# ── fixture selection tests ───────────────────────────────────────────────────
