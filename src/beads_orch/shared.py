"""Shared state in Beads (ADR-0081): orch's instance id."""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

from .config import C
from .util import log

INSTANCE_RE = re.compile(r"^orch-[0-9a-f]{12}$")
_cache: dict[str, str] = {}


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def instance_id() -> str:
    """The id `orch-<12 hex>` in `<data>/instance`, created once and cached per process."""
    path = C.data / "instance"
    key = str(path)
    if key in _cache:
        return _cache[key]
    C.data.mkdir(parents=True, exist_ok=True)
    found = _read(path)
    if found is None:
        new = "orch-" + secrets.token_hex(6)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:  # another orch process created it first
            found = _read(path)
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(new + "\n")
            _cache[key] = new
            return new
    if found is not None and INSTANCE_RE.match(found):
        _cache[key] = found
        return found
    new = "orch-" + secrets.token_hex(6)
    tmp = path.with_name(f"instance.{os.getpid()}.tmp")
    tmp.write_text(new + "\n", encoding="utf-8")
    os.replace(tmp, path)
    log(f"{path}: not an instance id, replaced by {new}")
    _cache[key] = new
    return new
