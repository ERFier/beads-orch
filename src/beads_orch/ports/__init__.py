"""Ports layer of the target architecture (ADR-0119, docs/architecture-target.md).

`typing.Protocol` interfaces for everything outside orch's own logic: the tracker (Beads), the
version control system (git), agent runs, gate runs, notifications, review hosts and spec
formats. Modules here import only the standard library, `core` and other `ports` modules.
Adapters in `adapters` implement them; the test fakes implement the same Protocols, and contract
tests run against both (candidate beads-orch-1yw7). These are stubs: the candidate that first
uses a port completes it.
"""
