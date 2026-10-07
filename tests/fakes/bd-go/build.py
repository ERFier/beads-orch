"""Build the fake-bd binaries for all four target platforms.

Builds into tests/fakes/bin/<goos>-<goarch>/ and writes the freshness manifest
tests/fakes/bin/SOURCE.sha256.

Manifest format (UTF-8, LF-terminated lines):
    source <hex>           SHA-256 over go.mod + *.go, sorted by relative path, LF-normalised
    go_version <string>    Go release tag, e.g. "go1.27.1"
    binary <path> <hex>    path relative to tests/fakes/bin/, SHA-256 of binary

Run from any directory:
    python tests/fakes/bd-go/build.py [--output <dir>]
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

# Script lives in tests/fakes/bd-go/; binaries go to tests/fakes/bin/
_BD_GO = Path(__file__).resolve().parent
_BIN = _BD_GO.parent / "bin"

_TARGETS: list[tuple[str, str, str]] = [
    ("windows", "amd64", "bd.exe"),
    ("linux", "amd64", "bd"),
    ("linux", "arm64", "bd"),
    ("darwin", "arm64", "bd"),
]


def _check_go_and_get_version() -> str:
    """Check that 'go' is on PATH; return the release tag (e.g. 'go1.27.1')."""
    try:
        result = subprocess.run(["go", "version"], capture_output=True, text=True, check=True)
    except FileNotFoundError:
        sys.exit(
            "build.py: 'go' not found on PATH — "
            "install the Go toolchain to build the fake-bd binaries "
            "(pinned version is in tests/fakes/bd-go/go.mod)"
        )
    # "go version go1.27.1 linux/amd64" -> "go1.27.1"
    return result.stdout.split()[2]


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


def _build_target(goos: str, goarch: str, binary_name: str, out_root: Path) -> Path:
    """Build one cross-compile target; return the path to the resulting binary."""
    out_dir = out_root / f"{goos}-{goarch}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / binary_name
    env = {**os.environ, "CGO_ENABLED": "0", "GOOS": goos, "GOARCH": goarch}
    subprocess.run(
        [
            "go",
            "build",
            "-trimpath",
            "-buildvcs=false",
            "-ldflags=-s -w",
            "-o",
            str(out_path),
            ".",
        ],
        cwd=str(_BD_GO),
        env=env,
        check=True,
    )
    return out_path


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_manifest(
    src_hash: str, go_ver: str, binaries: list[tuple[str, str]], out_root: Path
) -> None:
    out_root.mkdir(parents=True, exist_ok=True)
    lines = [f"source {src_hash}\n", f"go_version {go_ver}\n"]
    for rel_path, bin_hash in binaries:
        lines.append(f"binary {rel_path} {bin_hash}\n")
    (out_root / "SOURCE.sha256").write_text("".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Build fake-bd binaries for all four target platforms."
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=_BIN,
        metavar="DIR",
        help="Directory to write binaries into (default: tests/fakes/bin)",
    )
    args = parser.parse_args(argv)
    out_root: Path = args.output

    go_ver = _check_go_and_get_version()
    src_hash = _source_hash()
    print(f"source hash: {src_hash}")
    print(f"go version:  {go_ver}")
    binaries: list[tuple[str, str]] = []
    for goos, goarch, binary_name in _TARGETS:
        print(f"building {goos}-{goarch}/{binary_name} ...", flush=True)
        out_path = _build_target(goos, goarch, binary_name, out_root)
        bin_hash = _file_hash(out_path)
        binaries.append((f"{goos}-{goarch}/{binary_name}", bin_hash))
        print(f"  {bin_hash}")
    _write_manifest(src_hash, go_ver, binaries, out_root)
    print(f"wrote {out_root / 'SOURCE.sha256'}")


if __name__ == "__main__":
    main()
