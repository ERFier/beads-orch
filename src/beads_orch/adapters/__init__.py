"""Adapters layer of the target architecture (ADR-0119, docs/architecture-target.md).

Implementations of the ports: Beads, git, agent tools, gate backends, notification channels and
code hosts. Modules here may import `core`, `ports`, other `adapters` modules and the legacy
modules they wrap; `core`, `ports` and `services` never import them.
"""
