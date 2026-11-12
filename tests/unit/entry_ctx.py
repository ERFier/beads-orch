"""A `StepContext` over a stored-form entry dict, for tests that set up and read an entry.

The built-in step kinds read `ctx.record` and assign the next record to it (design Decision 6).
Here `record` is the record of `entry` on every read, and an assigned record is written back to
`entry`, so a test can arrange the run as a dict and look at the dict after the step.
"""

from __future__ import annotations

from beads_orch.app.pipeline import run as pipeline
from beads_orch.store.runs import stored


class EntryContext(pipeline.StepContext):
    @property  # type: ignore[override]
    def record(self):
        return pipeline._record_of_entry(self.kind, self.db, self.entry)

    @record.setter
    def record(self, rec) -> None:
        if rec is not None:
            self.entry.clear()
            self.entry.update(stored(rec))
