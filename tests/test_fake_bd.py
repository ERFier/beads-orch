"""Freshness test for the fake-bd Go binaries.

Fails when the Go source has changed but the committed binaries/manifest
were not rebuilt with python tests/fakes/bd-go/build.py.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

_BD_GO = Path(__file__).parent / "fakes" / "bd-go"
_BIN = Path(__file__).parent / "fakes" / "bin"
_MANIFEST = _BIN / "SOURCE.sha256"
_BUILD_COMMAND = "python tests/fakes/bd-go/build.py"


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
