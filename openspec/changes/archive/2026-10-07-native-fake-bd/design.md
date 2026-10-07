# Design

## Context

- `tests/fakes/bd` is a 45-line Python script that keeps one JSON file per Beads database (`$BEADS_DIR/db.json`). It supports `create`, `show`, `update`, `close`, `label`, `dep`, `memories`, `remember`, `ready` and `list`, and prints `ok` for anything else.
- `tests/conftest.py::install_fakes` wraps **every entry** in `tests/fakes/` in a distlib `.exe` launcher. It does this in a fresh `tmp_path/bin` for each test, which the `workspace` fixture puts first on PATH.
- `bd` is called by name from three places:
  - orch itself (`beads.bd` → `util.sh`)
  - the fake agent (`subprocess.run(["bd", ...])`)
  - the tests (`Workspace.bd`)
- `Workspace.issues` reads `db.json` directly and relies on the order of the issue map. So does `Workspace.open_ids`.
- Measured on the Windows development machine, in the same test run:

  | Call | Time per call |
  |---|---|
  | fake `bd` | 0.45–0.6 s (0.37 s until Python is ready, 0.31 s inside the script) |
  | `git` | 0.04 s |

  On an idle machine the fake `bd` takes 0.115 s.
- The repo has no CI configuration. The gate runs locally in agent worktrees, so the binaries have to work straight from a checkout.
- `.gitattributes` normalises everything to LF (`* text=auto eol=lf`).

See proposal.md for the motivation.

## Goals / Non-Goals

**Goals:**
- One native process per `bd` call on the four supported platforms, with the same observable behaviour as the Python fake.
- Running the suite needs only Python and the `dev` extra; Go is needed only to change the fake.
- Drift between source and binaries, or between the two fakes, makes the suite fail.

**Non-Goals:**
- Porting the fake agent or the fake `openspec` (about 18 and very few starts per flow test).
- Running orch in-process in the tests.
- Changing how many `bd` calls orch makes. That's a separate change (`reduce-bd-calls`).
- Splitting the gate into fast and full stages. That's a separate change (`two-stage-gate`).
- CI or release automation for the binaries.

## Decisions

### 1. Go for the native fake

The fake is rewritten in Go, with only the standard library and no module dependencies.

Alternatives considered:
- **In-process fake (patch `util.sh`, run `cli.main` in-process).** This would be fastest. It would also bypass the subprocess boundary that orch uses with the real `bd`: PATH lookup, `.exe` resolution on Windows, environment, stdout JSON and exit codes. And it needs global state (`C`, the kind and hook registries, loaded plugins) reset between tests. Rejected.
- **C.** Similar speed, but cross-compiling for four targets needs a toolchain per target. Go cross-compiles with `GOOS`/`GOARCH` and no extra tooling. Rejected.
- **Faster Python start-up (`-S`/`-I`, zipapp, no launcher).** On Windows, `bd` can only be started by name if it is an `.exe`, so the launcher stays and with it the second process. `python -S` saves only about 10 ms on an idle machine. Rejected.

### 2. "Standard library only" is scoped to the runtime package

The rule in ADR-0001, AGENTS.md and the agent notes means that the installed `beads_orch` package has no runtime dependencies.

Development and test tooling may use other tools if both of these hold:
- they live in the `dev` extra with upper bounds, or, for non-Python tools, they are pinned in the tool's own manifest (`go.mod`);
- they are not needed to install or run `orch`.

Go is allowed for test fakes only. This is a lasting decision that changes how ADR-0001 is read, so it gets its own ADR (ADR-0004, which clarifies ADR-0001 without superseding its other points). The wording of these files follows the ADR:
- `AGENTS.md`
- `README.md`
- `CONTRIBUTING.md`
- `docs/agents/architect.md`
- `docs/agents/implementer.md`
- `docs/agents/tester.md`

`pyproject.toml` keeps `dependencies = []`.

### 3. Repository layout

```
tests/fakes/
  agent, openspec, bd          # Python fakes; bd stays as reference and fallback
  bd-go/
    go.mod                     # module path, go and toolchain lines pin the version
    main.go                    # the fake
    build.py                   # stdlib Python build script
  bin/
    SOURCE.sha256              # manifest, see Decision 6
    windows-amd64/bd.exe
    linux-amd64/bd
    linux-arm64/bd
    darwin-arm64/bd
```

`install_fakes` changes so that it wraps only the regular files `agent` and `openspec`, plus `bd` when the Python fallback is active. It never wraps directories.

The build script is Python rather than a Makefile or shell script, so it runs the same way on Windows, Linux and macOS without extra tools.

### 4. How the fixture chooses the fake

A helper maps `platform.system()` and `platform.machine()` to Go's naming:
- `Windows`, `Linux`, `Darwin` → `windows`, `linux`, `darwin`
- `AMD64`/`x86_64` → `amd64`
- `arm64`/`aarch64` → `arm64`

If `tests/fakes/bin/<goos>-<goarch>/` contains the binary and `ORCH_TEST_FAKE_BD` is not `python`, the fixture builds PATH as:

1. the per-test launcher directory (`agent`, `openspec`)
2. the native `bin` directory, used directly from the repository and never copied
3. the original PATH

Otherwise the Python `bd` launcher goes into the per-test directory as today.

The binary is shared by all tests. Isolation comes from `BEADS_DIR`, which every caller already sets.

### 5. Behaviour the native fake must reproduce

The Python fake defines the behaviour, and the parity test (Decision 7) enforces it.

**Arguments**
- `--json` is dropped from the arguments wherever it appears.
- Options are found by the first exact match anywhere in the remaining arguments (`opt`).

**Database file**
- The prefix is the base name of the parent of `BEADS_DIR` (trailing separators ignored).
- `BEADS_DIR` is created if it is missing.
- New databases start as `{"n": 0, "i": {}, "kids": {}}`.
- Writes use one-space indentation, like the Python fake (`indent=1`).

**Ids**
- Top-level ids are `<prefix>-<n as 3+ hex digits>`.
- Child ids are `<parent>.<k>`, with a per-parent counter in `kids`.

**Order**
- The issue map `i` keeps insertion order when read and written. Go maps are unordered, so the fake stores issues as an ordered list of ids plus a map, and writes `i` in that order.
- `ready` is a stable sort by priority over that order. `list` keeps that order.

**Issue fields**
- Fields are written in the Python fake's order: `id`, `title`, `description`, `priority`, `issue_type`, `status`, `labels`, `deps`.
- `links` is written only once a non-`blocks` dependency was added.
- `deps` holds plain ids; `links` holds `[id, type]` pairs.

**Output**
- JSON on stdout. Non-ASCII characters are escaped as `\uXXXX`, like Python's `ensure_ascii`. HTML escaping is off.
- An unknown command prints `ok`.

**Exit codes**
- `show` of a missing id exits 1.
- Any other access to a missing id (`update`, `close`, `label`, `dep`) exits non-zero, as the Python fake does with a `KeyError`.

Equality is defined on parsed JSON (spec), so whitespace differences between `json.dumps` and Go's encoder don't matter.

### 6. Freshness check by source hash, not by rebuilding

`build.py` builds each target with:

```
CGO_ENABLED=0 GOOS=<os> GOARCH=<arch> go build -trimpath -buildvcs=false -ldflags="-s -w" -o ../bin/<os>-<arch>/bd[.exe]
```

It then writes `tests/fakes/bin/SOURCE.sha256` containing:
- the SHA-256 over `go.mod` and all `*.go` files, sorted by path and read as LF bytes;
- the Go version used;
- the SHA-256 of each binary.

The freshness test computes the source hash in Python and compares it with the manifest. On a mismatch it fails with: `run: python tests/fakes/bd-go/build.py`.

Alternative considered: rebuilding in the test and comparing bytes. That needs Go at test time, and the bytes differ between Go versions even with `-trimpath`. Rejected. Reviewers can still reproduce the binaries with the toolchain pinned in `go.mod` and compare them with the hashes in the manifest.

### 7. Parity test

`tests/test_fake_bd.py` runs one fixed command sequence against each fake in its own `BEADS_DIR`. It covers every command and option in Decision 5:
- creating with and without a parent
- equal priorities, to check order
- a non-ASCII title
- `dep add` with and without `--type`
- `show` of a missing id

It compares exit codes, parsed outputs and the parsed `db.json`. The issue order is compared as a key list.

The test calls the Python fake through `sys.executable tests/fakes/bd` directly, without a launcher. It is skipped only when no native binary exists for the platform.

### 8. Git handling of the binaries

- `.gitattributes` gets `tests/fakes/bin/** binary`. Without it, the global `text=auto eol=lf` could misclassify a binary as text.
- The three non-Windows binaries are committed with mode `100755` (`git update-index --chmod=+x`), so Linux and macOS checkouts can run them.
- On Windows the mode is ignored.

## Risks / Trade-offs

- **[Binaries grow the history: about 1.5–2.5 MB per target per rebuild.]** → Rebuild only when the source changes; the freshness hash makes unnecessary rebuilds visible as diffs. The fake changes rarely.
- **[Committed binaries are not reviewable like source.]** → Reproducible build with a pinned toolchain, and binary hashes in the manifest that a reviewer can check by rebuilding. The binary has no network or filesystem access beyond `BEADS_DIR`.
- **[Endpoint security may still slow down or quarantine an unsigned `.exe` in the repo.]** → The binary sits at a stable path instead of a new temp copy per test, which reputation caches handle better. Measure before and after on the affected machine (task). If it gets quarantined, use `ORCH_TEST_FAKE_BD=python` and ask IT for an exclusion.
- **[The two fakes drift apart when someone extends only one.]** → The parity test fails. The tester notes (`docs/agents/tester.md`) say to extend both together.
- **[A platform outside the four targets (e.g. `darwin/amd64`, `windows/arm64`) stays slow.]** → The fallback keeps it working. Adding a target is one line in `build.py`.
- **[The Python `bd` fallback stops being exercised day to day on the main platforms.]** → The parity test runs it on every run.

## Migration Plan

- Developers: none, beyond pulling. No Go installation is needed to run the tests.
- Rollback: delete `tests/fakes/bin/`. The fixture falls back to the Python fake automatically.

## Open Questions

- Should the per-test launchers for `agent` and `openspec` also move to a stable directory? That's measurable after this change, and it doesn't affect the design here.
