"""GateRunner over the legacy gate of `gitops` (`_gate_of`)."""

from __future__ import annotations

import time

from ..ports.gate_runner import GateOutcome, GateRequest


class GitGateRunner:
    """Run the merge gate of one ticket; the gate's pass state stays inside `gitops`.

    `target` is the branch the gate compares against (`changed_base=refs/heads/<target>`); the
    runner carries it because `GateRequest` does not.
    """

    def __init__(self, s: dict, db: str, tid: str, issue: dict, target: str = "") -> None:
        self.s, self.db, self.tid, self.issue, self.target = s, db, tid, issue, target

    def run(self, request: GateRequest) -> GateOutcome:
        from .. import gitops  # module attribute at call time, so monkeypatches keep working

        start = time.monotonic()
        ok, why, kind = gitops._gate_of(
            self.s,
            self.db,
            self.tid,
            self.issue,
            request.checkout,
            merge=True,
            scope=request.scope,
            changed_base=f"refs/heads/{self.target}",
        )
        failure = None if ok else ("env" if kind == "env" else "code")
        return GateOutcome(ok, time.monotonic() - start, failure, why or "")
