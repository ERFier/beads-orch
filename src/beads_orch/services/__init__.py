"""Services layer of the target architecture (ADR-0119, docs/architecture-target.md).

Use cases that drive units: the merge service (beads-orch-ycti), the admission manager
(beads-orch-uyhw), the read model (beads-orch-gdpg) and the flow engine (beads-orch-26ha).
Modules here import only the standard library, `core`, `ports` and other `services` modules;
they reach the outside world only through ports passed to them.
"""
