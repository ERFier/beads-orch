"""Core layer of the target architecture (ADR-0119, docs/architecture-target.md).

Pure domain types: unit kinds, unit references and records, and domain events. Modules here
import only the standard library and other `core` modules; no process, no file, no `bd`, no git.
"""
