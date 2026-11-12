"""Platform layer of the target architecture (ADR-0168 Decision 2, docs/architecture-target.md).

Shared infrastructure of the outer layers: process and file helpers, logging, configuration
loading and the key catalog, secrets, the schedule, the run journal and progress, the plugin
registry, and the agent environment. Modules here import only `core`, `ports` and `platform`;
`store`, `adapters`, `app` and the legacy layer may import them, `core`, `ports` and `services`
may not.
"""
