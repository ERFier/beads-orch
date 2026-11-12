# ADR-0004: "Standard library only" applies to the runtime package

Status: Accepted · Date: 2026-10-07 · Clarifies ADR-0001 · Amended by ADR-0035 (Decision 1: optional runtime extras), ADR-0077 (through ADR-0035: argcomplete is the second optional extra, `completion`, imported only by `cli.py`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0035](0035-secrets.md) (D1): optional runtime extras allowed (keyring); [ADR-0077](0077-completion-ids.md) (D1): argcomplete is the second optional extra, completion.

## Context

ADR-0001 Decision 1 ends "There are no runtime dependencies." AGENTS.md and the agent notes repeat the rule as "standard library only". These were written about the installed `beads_orch` package: the dispatcher runs agents and should not pull anything else into a workspace's environment.

The native-fake-bd change rewrites the test fake `bd` in Go, because the Python fake starts a second process per call and that dominates the suite's wall-clock time (0.45–0.6 s per call on the Windows development machine, against 0.04 s for `git`). Go cross-compiles the fake for the four supported platforms with no extra toolchain. This raises a question the current wording does not answer: does "standard library only" forbid a non-Python development tool that never ships with `orch`?

The answer has to be durable — it governs every future test or build tool, not just this one fake — and it changes how ADR-0001 Decision 1 is read. So it is recorded as its own ADR rather than as a note on ADR-0001 or as prose buried in a change.

## Decision

1. **Scope.** "No runtime dependencies" means the installed `beads_orch` package. Concretely, `pyproject.toml` keeps `dependencies = []`, and nothing that is required to install or run `orch` may be added outside the standard library.
2. **Development and test tooling** may use other tools when both of these hold:
   - they live in the `dev` extra with upper bounds, or, for non-Python tools, they are pinned in the tool's own manifest (Go in `tests/fakes/bd-go/go.mod`);
   - they are not needed to install or run `orch`.
3. **Go is allowed for test fakes only.** It is not a runtime dependency, is not needed to run the test suite from a checkout (the binaries are committed and there is a Python fallback), and is needed only to change the fake.

This clarifies ADR-0001 without superseding it: ADR-0001's other decisions (packaging, configuration discovery, prompts, module split, extension points, self-hosting) are unchanged.

## Rejected alternatives

These are the alternatives to the native Go fake that the scope decision rests on; see native-fake-bd design Decision 1.

- **In-process fake (patch `util.sh`, run `cli.main` in-process).** Fastest, but it bypasses the subprocess boundary orch uses with the real `bd` (PATH lookup, `.exe` resolution on Windows, environment, stdout JSON and exit codes) and needs global state reset between tests. Rejected.
- **C.** Similar speed, but cross-compiling for four targets needs a toolchain per target. Go cross-compiles with `GOOS`/`GOARCH` and no extra tooling. Rejected.
- **Faster Python start-up (`-S`/`-I`, zipapp, no launcher).** On Windows `bd` can only be started by name if it is an `.exe`, so the launcher and its second process stay; `python -S` saves only about 10 ms on an idle machine. Rejected.

## Consequences

- A runtime dependency still needs a superseding ADR; this ADR does not loosen that.
- Non-Python development tools are now permitted when pinned in their own manifest and not required to install or run `orch`. The policy wording in AGENTS.md, README.md, CONTRIBUTING.md and the agent notes follows this ADR (separate ticket).
- `tests/fakes/bd-go/go.mod` pins the Go version that builds the committed fake. Reviewers reproduce the binaries from that pin.
- Running the test suite still needs only Python and the `dev` extra; Go is needed only to change the fake.
