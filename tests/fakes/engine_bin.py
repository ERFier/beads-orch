"""Install wrappers that keep engine tests away from real container engines."""

from __future__ import annotations

import json
from pathlib import Path
import shlex
import sys


ENV_FILE = "fake-env.json"


def engine_env(directory: Path, values: dict[str, str]) -> None:
    """Merge fake-engine settings into the file the wrappers read (survives an env allow-list)."""
    path = directory / ENV_FILE
    current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    current.update(values)
    path.write_text(json.dumps(current), encoding="utf-8")


def engine_bin(tmp_path: Path, engine: str = "podman") -> Path:
    """Return a directory to prepend to PATH for either engine family."""
    if engine not in ("podman", "docker"):
        raise ValueError(f"unsupported fake engine: {engine}")
    directory = tmp_path / "engine-bin"
    directory.mkdir(exist_ok=True)
    fake = Path(__file__).with_name("engine")
    for name in ("podman", "docker", "podman-compose"):
        wrapper = directory / name
        command = shlex.join(
            [sys.executable, str(fake), "--as", name, "--env-file", str(directory / ENV_FILE)]
        )
        wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
    return directory
