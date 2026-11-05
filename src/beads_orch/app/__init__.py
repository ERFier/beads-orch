"""App layer of the target architecture (ADR-0119, docs/architecture-target.md).

The composition root: builds services with their adapters and stores and hands them to the
loop and the commands. It may import every layer; only legacy modules (`loop`, `cli`) import it.
"""
