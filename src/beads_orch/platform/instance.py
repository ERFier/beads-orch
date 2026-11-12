"""orch's instance id in the data directory (ADR-0081).

Moved from `shared` in legacy-dissolution P2-6: every `bd` call needs it.
"""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

from . import util
from .config import C
from .util import log

INSTANCE_RE = re.compile(r"^orch-[0-9a-f]{12}$")


_cache: dict[str, str] = {}


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def known_instance_id() -> str | None:
    """The id `<data>/instance` already holds, or None; creates nothing (read-only commands)."""
    data = getattr(C, "data", None)
    if data is None:  # no workspace loaded
        return None
    key = str(data / "instance")
    if key not in _cache:
        found = _read(data / "instance")
        if found is None or not INSTANCE_RE.match(found):
            return None
        _cache[key] = found
    return _cache[key]


def instance_id() -> str:
    """The id `orch-<12 hex>` in `<data>/instance`, created once and cached per process."""
    data = getattr(C, "data", None)
    if data is None:  # no workspace loaded: an id for this process only
        return _cache.setdefault("", "orch-" + secrets.token_hex(6))
    path = data / "instance"
    key = str(path)
    if key in _cache:
        return _cache[key]
    data.mkdir(parents=True, exist_ok=True)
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
    util.atomic_write(path, new + "\n")
    log(f"{path}: not an instance id, replaced by {new}")
    _cache[key] = new
    return new
