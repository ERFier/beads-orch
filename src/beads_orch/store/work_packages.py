"""Work package records over the `wps` section of `state.json` (ADR-0136).

`StateWorkPackages` is a view over one pass's state dict `s` and the only code besides
`state.py` that knows how the `wps` section is laid out. Module-level imports stay at `core`,
`ports`, `config` and `util`.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from ..core.units import StaleRecord, WorkPackageRecord
from ..platform.config import C
from ..platform.config import key as state_key
from ._fields import malformed, thaw


def _system() -> str:
    return str(getattr(C, "system", ""))


class StateWorkPackages:
    """`WorkPackageRepository` over the state dict of one pass."""

    def __init__(self, s: dict) -> None:
        self._s = s

    def _read(self) -> dict:
        sec = self._s.get("wps")
        return sec if isinstance(sec, dict) else {}

    def _build(self, tid: str, raw: object) -> WorkPackageRecord | None:
        if not isinstance(raw, dict):
            return None
        system = _system()
        entry_key = f"work-package:{state_key(system, tid)}"
        ok = True
        for name in ("db", "epic"):
            if not isinstance(raw.get(name), str):
                malformed(entry_key, name, raw.get(name))
                ok = False
        if not ok:
            return None
        return WorkPackageRecord(
            db=system,
            key=tid,
            target=raw["db"],
            epic=raw["epic"],
            extra={k: v for k, v in raw.items() if k not in ("db", "epic")},
        )

    def get(self, sys_tid: str) -> WorkPackageRecord | None:
        return self._build(sys_tid, self._read().get(sys_tid))

    def has(self, sys_tid: str) -> bool:
        """True when the `wps` section is a dict with this key, whatever the value is."""
        return sys_tid in self._read()

    def packages(self) -> Iterator[WorkPackageRecord]:
        sec = self._read()
        for tid in sorted(k for k in sec if isinstance(k, str)):
            rec = self._build(tid, sec[tid])
            if rec is not None:
                yield rec

    def delegate(self, record: WorkPackageRecord) -> WorkPackageRecord:
        tid = record.key
        old = self._read().get(tid)
        if old is not None:
            if (
                isinstance(old, dict)
                and old.get("db") == record.target
                and (old.get("epic") == record.epic)
            ):
                return self._build(tid, old) or record
            raise StaleRecord(f"{state_key(record.db, tid)}: delegated with other values")
        section = self._s.get("wps")
        if not isinstance(section, dict):
            section = self._s["wps"] = {}
        entry: dict[str, Any] = thaw(record.stored())
        section[tid] = entry
        return record

    def finish(self, sys_tid: str) -> None:
        self._read().pop(sys_tid, None)


def work_packages(s: dict) -> StateWorkPackages:
    """Build the repository over a pass's state dict."""
    return StateWorkPackages(s)
