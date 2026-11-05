"""Store layer of the target architecture (ADR-0119, docs/architecture-target.md).

Repositories of unit records and the event outbox, over today's storage (state.json and the
Beads orch record). Modules here may import `core`, `ports`, other `store` modules and the
legacy modules they wrap; `core`, `ports` and `services` never import them.
"""
