"""Install wrappers that keep engine tests away from real container engines."""

from __future__ import annotations

from pathlib import Path
import shlex
import sys


def engine_bin(tmp_path: Path, engine: str = "podman") -> Path:
    """Return a directory to prepend to PATH for either engine family."""
    if engine not in ("podman", "docker"):
        raise ValueError(f"unsupported fake engine: {engine}")
    directory = tmp_path / "engine-bin"
    directory.mkdir(exist_ok=True)
    fake = Path(__file__).with_name("engine")
    for name in ("podman", "docker", "podman-compose"):
        wrapper = directory / name
        command = shlex.join([sys.executable, str(fake), "--as", name])
        wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
    return directory
