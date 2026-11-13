"""Merge steps in the `merges` section of state.json, keyed by `str(unit)` (ADR-0140).

`steps(s)` wraps the state dict `s` and reads and writes `s["merges"]`; saving the state is
the caller's job (`save_state` merges the section per key). An entry with an unknown kind or a
missing or malformed field is skipped when read. An entry is listed only under its own key
(`str(unit)` of its `unit` field); `drop_misfiled` removes the others that parse (REQ-680).
Module-level imports stay at `core`, `ports`.
"""

from __future__ import annotations

from typing import Any

from ..core.merge import MergeKind, MergeStep
from ..core.units import RECORD_SCHEMA, UnitRef
from ..ports.merge import MergeSteps

_STR_FIELDS = ("source", "target", "pinned", "at")


def _step_from(raw: object) -> MergeStep | None:
    if not isinstance(raw, dict):
        return None
    try:
        unit = UnitRef.parse(raw["unit"])
        kind = MergeKind(raw["kind"])
    except (KeyError, ValueError, TypeError):
        return None
    source, target, pinned, at = (raw.get(name) for name in _STR_FIELDS)
    if not (
        isinstance(source, str)
        and isinstance(target, str)
        and isinstance(pinned, str)
        and isinstance(at, str)
    ):
        return None
    return MergeStep(unit, kind, source, target, pinned, at, raw.get("closed") is True)


class StateMergeSteps:
    def __init__(self, s: dict[str, Any]) -> None:
        self._s = s

    def _section(self) -> dict[str, Any]:
        section = self._s.get("merges")
        if not isinstance(section, dict):
            section = self._s["merges"] = {}
        return section

    def get(self, unit: UnitRef) -> MergeStep | None:
        return _step_from(self._section().get(str(unit)))

    def put(self, step: MergeStep) -> None:
        entry: dict[str, Any] = {
            "schema": RECORD_SCHEMA,
            "unit": str(step.unit),
            "kind": step.kind.value,
            "source": step.source,
            "target": step.target,
            "pinned": step.pinned,
            "at": step.at,
        }
        if step.closed:
            entry["closed"] = True
        self._section()[str(step.unit)] = entry

    def drop(self, unit: UnitRef) -> None:
        self._section().pop(str(unit), None)

    def all(self) -> tuple[MergeStep, ...]:
        found = ((key, _step_from(raw)) for key, raw in self._section().items())
        return tuple(step for key, step in found if step is not None and key == str(step.unit))

    def drop_misfiled(self) -> tuple[str, ...]:
        section = self._section()
        bad = []
        for key, raw in section.items():
            step = _step_from(raw)
            if step is not None and key != str(step.unit):
                bad.append(key)
        for key in bad:
            del section[key]
        return tuple(bad)


def steps(s: dict[str, Any]) -> MergeSteps:
    return StateMergeSteps(s)
