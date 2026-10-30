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
    tmp = path.with_name(f"instance.{os.getpid()}.tmp")
    if found is None:
        # Fill a private file, then link it into place: a reader never sees an empty `instance`.
        new = "orch-" + secrets.token_hex(6)
        tmp.write_text(new + "\n", encoding="utf-8")
        try:
            os.link(tmp, path)
        except FileExistsError:  # another orch process created it first
            found = _read(path)
        else:
            _cache[key] = new
            return new
        finally:
            tmp.unlink(missing_ok=True)
    if found is not None and INSTANCE_RE.match(found):
        _cache[key] = found
        return found
    new = "orch-" + secrets.token_hex(6)
    tmp.write_text(new + "\n", encoding="utf-8")
    os.replace(tmp, path)
    log(f"{path}: not an instance id, replaced by {new}")
    _cache[key] = new
    return new
