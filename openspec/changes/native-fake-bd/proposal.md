# Proposal

## Why

The test suite is the acceptance gate for every ticket in this repo, and on Windows it takes about 10m41s (31 tests). Measurements on the development machine show where the time goes. `tests/test_flow.py::test_full_flow_from_system_plan_to_merged_work` alone starts 324 fake `bd` processes at about 0.6 s each. That is about 193 s of the test's roughly 210 s. The 242 `git` calls in the same test cost 0.04 s each.

The fake `bd` is a Python script wrapped in a distlib `.exe` launcher. Every call therefore starts two processes and a full interpreter, which reads a few hundred files before the script runs. Endpoint security software (ESET Inspect on the measured machine) multiplies exactly that cost.

The gate runs on every agent attempt, so a small ticket costs about 10 minutes per attempt in gate time alone. A native fake keeps the same process boundary that orch uses with the real `bd`, without the interpreter start-up.

## What Changes

- **The fake `bd` is reimplemented in Go** under `tests/fakes/bd-go/`. It keeps the same command-line behaviour, the same `BEADS_DIR` handling and the same `db.json` format as `tests/fakes/bd`, including the order of issues in its output.
- **Prebuilt binaries are committed** for `windows/amd64`, `linux/amd64`, `linux/arm64` and `darwin/arm64`. They are built reproducibly with `-trimpath`. Running the tests does not require Go; only changing the fake does.
- **A stdlib Python build script** builds all targets and records a hash of the Go source next to the binaries.
- **The test fixture puts the binary directory for the current platform directly on PATH.** It no longer copies a launcher into every test's temporary directory.
- **Fallback:** on a platform without a binary, or when explicitly requested through an environment variable, the fixture installs the existing Python fake as before. `tests/fakes/bd` stays as the reference implementation.
- **A parity test** runs the same command sequence against both fakes and compares their output and the resulting `db.json`.
- **A freshness test** fails when the Go source changed but the binaries were not rebuilt.
- **The fake agent and the fake `openspec` stay in Python.** They are started rarely (about 18 times per flow test).
- **Policy clarification:** "standard library only" applies to the `beads_orch` package at runtime. Go is allowed as a development tool, for test fakes only. This is a decision against the current wording of ADR-0001 and is recorded in design.md, so planning creates an ADR ticket for it.
- **Docs and agent notes** are updated to the clarified policy and to the new fake:
  - `AGENTS.md`, `README.md` and `CONTRIBUTING.md`
  - `docs/agents/architect.md`, `docs/agents/implementer.md` and `docs/agents/tester.md`

## Capabilities

### New Capabilities

- `test-harness`: the offline test environment of orch's own suite. It covers which fakes stand in for `bd`, the coding agent and `openspec`, how they are provided on PATH per platform, the behaviour the fake `bd` must reproduce, and how the committed fake binaries are kept in sync with their source.

### Modified Capabilities

None. There are no main specs yet, and the dispatcher's runtime behaviour does not change.

## Impact

- **Tests:**
  - `tests/conftest.py`: `install_fakes` and the `workspace` fixture
  - new `tests/fakes/bd-go/` (Go module, source, build script)
  - new `tests/fakes/bin/<goos>-<goarch>/bd[.exe]` plus a source-hash manifest
  - new tests for parity and freshness
- **Repository:**
  - `.gitattributes` marks the fake binaries as binary.
  - The Linux and macOS binaries are committed with the executable bit.
  - About 1.5 to 2.5 MB per binary is added to the history on each rebuild.
- **Tooling:**
  - Go is needed only to change the fake; the version is pinned in `go.mod`.
  - `distlib` stays in the `dev` extra for the Python fakes.
  - No change to `pyproject.toml` runtime dependencies (still none).
- **Unchanged:**
  - `src/beads_orch` (no runtime code changes)
  - `orch.toml` keys
  - result-file fields
  - bundled prompts
- **Docs:** the policy wording in the files listed above, plus an ADR clarifying ADR-0001.
- **Success measure:** on the measured Windows machine, `tests/test_flow.py` drops from 176–214 s to under 50 s, and the full suite drops accordingly. Linux and macOS behaviour is unchanged.
- **Changelog:** no fragment. The change is not visible to users of `orch`.
