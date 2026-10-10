# ADR-0005: CI rebuild-and-compare of fake-`bd` binaries

Status: Accepted · Date: 2026-10-07 · Builds on ADR-0004

## Context

The native fake `bd` (native-fake-bd) commits prebuilt binaries under `tests/fakes/bin/<goos>-<goarch>/bd[.exe]` and a manifest `tests/fakes/bin/SOURCE.sha256` (source hash, Go version, one `binary <relpath> <sha256>` line per target). The test fixture runs one of these binaries directly from the repo via PATH injection, so a tampered or substituted binary executes arbitrary code inside the test trust boundary. The security model for this (beads-orch-ca6) records it as risk **R-1** and defines three requirements in `docs/security/threat-model.md`:

- **REQ-1** — a Python-only freshness test that hashes each committed binary against the manifest and checks the Go version. It forces a *lone* binary swap to also edit the manifest, but a **source-preserving swap** (binary changed without touching the Go source, with the manifest hash edited to match in the same commit) passes it.
- **REQ-2** — a mandatory reviewer out-of-band reproducible rebuild and byte-compare. This is the only control that catches a source-preserving swap, but it is a *manual* step a merge can skip.
- **REQ-3** — an *automated* Go-available CI rebuild-and-byte-compare, the only control that catches a source-preserving swap without relying on a human.

This ADR records how REQ-3 is built. REQ-3 verbatim (`docs/security/threat-model.md`):

> To make the binary⇄source tie automatic rather than a manual reviewer step, a CI job (where the pinned Go toolchain is available — separate from the offline `pytest` gate, which stays Go-less per the "Tests are offline" non-negotiable) SHOULD reproducibly rebuild all `tests/fakes/bin/**` targets and fail if any rebuilt binary is not byte-identical to the committed one, or if the manifest's per-binary hashes or Go version do not match. This is the only control that catches a source-preserving binary swap without relying on a human.

Facts this decision builds on:

- There is **no CI in the repo today** — no `.github/` directory. This ADR introduces the first CI workflow. The remote is GitHub (`github.com/tommylehmann/beads-orch`).
- `tests/fakes/bd-go/go.mod` pins the toolchain (`go 1.27`, `toolchain go1.27.1`).
- `tests/fakes/bd-go/build.py` already builds all four targets (windows-amd64, linux-amd64, linux-arm64, darwin-arm64) with `CGO_ENABLED=0 -trimpath -buildvcs=false -ldflags="-s -w"`, in place under `tests/fakes/bin/<goos>-<goarch>/`, and rewrites `SOURCE.sha256` (source hash, `go_version`, per-binary hash lines) from the freshly built bytes and the detected `go version`. It exits non-zero naming `go` if the toolchain is missing.
- Because `build.py` rewrites **both** the binaries and the manifest in place from the actual rebuilt bytes, a single `git diff --exit-code -- tests/fakes/bin/` after a build detects a byte-level binary mismatch **and** a manifest per-binary-hash / `go_version` mismatch in one step.

## Decision

Add the repo's first CI workflow to implement REQ-3. The design settles the following.

1. **Platform.** GitHub Actions, in a new workflow file `.github/workflows/fake-bd-integrity.yml`. This is the first workflow in the repo; it introduces the `.github/workflows/` directory.

2. **Triggers.** `pull_request` and `push` targeting `develop` and `main`, plus `workflow_dispatch` for manual runs. The job runs on **all** PRs to `develop`/`main` with **no path filter**. Rationale: a source-preserving swap can touch only `tests/fakes/bin/`, which a `tests/fakes/**` path filter would still cover — but a path filter is itself a control a reviewer could sidestep (e.g. by arranging a PR so the filter does not fire, or by editing the filter). Running unconditionally means the integrity check cannot be dropped by editing files elsewhere. The build is cheap (four cross-compiles of a tiny fake), so running it on every PR is affordable.

3. **Go pinning.** Install Go with `actions/setup-go` using `go-version-file: tests/fakes/bd-go/go.mod`, so the CI Go version tracks the pin in `go.mod` with **no second source of truth**. The job additionally asserts that the resolved `go version` equals the `go_version` line in the rebuilt `SOURCE.sha256` (which `build.py` writes from the detected toolchain); any divergence between the installed toolchain and the manifest surfaces as a manifest diff in step 4.

4. **Mechanics.** The job steps are:
   1. `actions/checkout` (pinned by SHA — see point 7).
   2. `actions/setup-go` with `go-version-file: tests/fakes/bd-go/go.mod` (pinned by SHA).
   3. `python tests/fakes/bd-go/build.py` — rebuilds all four targets in place and rewrites `SOURCE.sha256` from the rebuilt bytes and the detected Go version.
   4. `git diff --exit-code -- tests/fakes/bin/` — the byte-compare-and-manifest check. The step's failure message **MUST name `python tests/fakes/bd-go/build.py`** so a developer knows how to reproduce and fix a legitimate drift.

   This **single-diff** approach is the whole check. Because `build.py` writes the binaries and the manifest from the same rebuilt bytes, `git diff --exit-code -- tests/fakes/bin/` is non-empty exactly when a committed binary differs from its reproducible rebuild (per-binary bytes) **or** the committed manifest differs from the freshly derived one (per-binary hashes or `go_version`). One diff therefore covers both halves of REQ-3 with no separate hashing or version-comparison logic to keep in sync.

5. **Separation from the gate.** This job is **Go-REQUIRED** and is **not** the `pytest` gate. The offline gate (`ruff check . && ruff format --check . && pytest`) stays **Go-less**: a plain checkout runs the whole suite with Python only, using the committed binaries (and the `ORCH_TEST_FAKE_BD=python` fallback). Running Go **here does not violate the "Tests are offline" non-negotiable** (AGENTS.md: "Tests are offline. They use the fakes in `tests/fakes/` … and temporary git repos. They never call a real model or a real Beads database."), because:
   - the control lives in **CI**, not in `pytest`; no test imports or invokes Go, and the suite neither requires nor detects a Go toolchain;
   - the job touches no network service, no real model and no real Beads database — it only rebuilds local source and diffs the working tree;
   - a developer or the dispatcher's acceptance gate still runs the suite offline, Python-only, from a checkout.

6. **Blocking policy.** Per REQ-3 this control **"blocks release: No"** — it is recommended, not release-gating, and raises assurance at the cost of requiring Go in CI. It **SHOULD**, however, be a **required check that fails the PR** so that a source-preserving swap is surfaced on the PR rather than silently passing. Chosen status: **advisory for release, required-and-failing for the PR check**. A broken toolchain or GitHub Actions outage therefore blocks a PR but not an emergency release cut outside CI; REQ-2's reviewer rebuild remains the backstop if the job cannot run.

7. **Supply chain.** All third-party actions (`actions/checkout`, `actions/setup-go`) are pinned by **commit SHA**, not by tag or branch, so a moved tag cannot change what runs. The implementer records the chosen SHA and the human-readable version next to it in a comment.

8. **ADR-0004.** No new **runtime** dependency is introduced. Go stays **dev/test-only and, here, CI-only**: it is not added to `pyproject.toml`, is not needed to install or run `orch`, and is not needed to run the suite from a checkout. `pyproject.toml` keeps `dependencies = []`. This is consistent with ADR-0004 (which scopes "no runtime dependencies" to the installed `beads_orch` package and already permits Go as a pinned non-Python test tool); ADR-0004 is not loosened or superseded.

Source: this decision implements **REQ-3** and mitigates **R-1** from `docs/security/threat-model.md`, whose security architecture was completed in **beads-orch-ca6** (threat model, STRIDE table, DFD `CIZONE`/`CI` node and risk register already analyse this job). No new `role:security-arch` ticket is required for it.

## Rejected alternatives

- **Path-filter the triggers on `tests/fakes/**` and the workflow file.** Cheaper on unrelated PRs, but it makes the integrity check skippable: a reviewer who can shape which files a PR touches, or who edits the filter, can arrange for the job not to fire. The build is cheap enough that running it on every PR to `develop`/`main` removes that escape hatch. Rejected (point 2).
- **A separate per-binary hash + Go-version comparison step instead of one `git diff`.** Re-implements in the workflow exactly what `build.py` already writes into `SOURCE.sha256`, creating a second place to keep the hashing and version logic correct. The single `git diff --exit-code -- tests/fakes/bin/` already covers both the per-binary bytes and the manifest because `build.py` rewrites both in place. Rejected (point 4).
- **Pin Go with a literal `go-version:` in the workflow.** Introduces a second source of truth for the toolchain version that can drift from `tests/fakes/bd-go/go.mod`. `go-version-file` reads the pin directly. Rejected (point 3).
- **Fold the rebuild into `pytest` (run Go from a test).** Would make the suite require a Go toolchain and break "Tests are offline" / the Go-less gate. The control belongs in CI, separate from the offline gate. Rejected (point 5).
- **Pin third-party actions by tag (`@v4`).** Tags are mutable; a compromised or re-pointed tag changes what runs in CI. SHA pinning is the supply-chain norm for Actions. Rejected (point 7).
- **Make the job release-gating (blocks release: Yes).** REQ-3 is explicitly recommended, not release-gating; forcing it would make a CI outage or a Go-toolchain break stop a release even though REQ-2's reviewer rebuild can serve as the backstop. Rejected (point 6).

## Consequences

- The repo gains its first CI workflow and a `.github/workflows/` directory. Future workflows live alongside it.
- The binary⇄source tie for `tests/fakes/bin/**` becomes **automatic**: a source-preserving swap (R-1's sharp sub-case) is caught by CI on the PR, not only by a manual reviewer rebuild (REQ-2). R-1's residual improves from "manual rebuild a merge can skip" to "automated check on every PR", while REQ-2 stays the backstop for when CI cannot run.
- Go becomes **required in CI** but remains unnecessary for installing or running `orch` and for running the offline suite. The offline Go-less gate is unchanged.
- **Follow-up edits to be PLANNED (not done in this ticket):**
  - **The workflow file** `.github/workflows/fake-bd-integrity.yml` implementing points 1–7 (new ticket; mark `security-sensitive` — it changes git/CI operations around the trusted binary store). Its acceptance should include a regression check that an unmodified tree passes (REQ-3 case a) and that a source-preserving binary+manifest swap fails the `git diff` step (REQ-3 case b); and it must pin the `actions/*` SHAs.
  - **A regression test** for the swap-is-caught behaviour. Because the suite is offline and Go-less, this cannot run the real CI job; plan either a Python-level test that simulates the rebuild-and-diff on a throwaway tree, or an assertion over the committed workflow file that it invokes `build.py` and `git diff --exit-code -- tests/fakes/bin/` with the failure message naming the rebuild command. The planner picks the form; it must not introduce a Go dependency into `pytest` (REQ-3 case c).
  - **Docs references** to the new job: a line in `CONTRIBUTING.md` and/or `docs/agents/tester.md` next to the REQ-2 reviewer-rebuild step noting that CI also rebuilds-and-compares, and a mention in `docs/architecture.md` if the CI control is listed there. These are separate tickets; this ADR does not edit them.
- REQ-3 does not supersede REQ-1 or REQ-2: the Python-only freshness check (REQ-1) and the mandatory reviewer rebuild (REQ-2) remain, so integrity does not depend on CI being green.
