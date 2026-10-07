# Threat model (initial)

Status: Draft · to be completed by the security architect as DFD, STRIDE table, requirements and risk register. The sections below are complete for the **committed test-fake binaries** (`tests/fakes/bin/**`); the rest of the model is still a control summary.

### Implementation status of the test-fake controls (as of beads-orch-e2i)

The `native-fake-bd` change is **partly landed**, so the model below distinguishes *designed* controls from *present* ones:

| Control | State |
|---|---|
| Committed binaries + `SOURCE.sha256` (source hash, Go version, **per-binary hashes**) | **present** — `tests/fakes/bin/**`, committed with `100755` on the Unix binaries |
| Reproducible build (`build.py`, pinned toolchain, `-trimpath`) | **present** |
| `.gitattributes tests/fakes/bin/** binary` (changes show as binary diffs) | **present** |
| Offline freshness test — **source-hash** half | **present** — `tests/test_fake_bd.py` recomputes the source hash over `go.mod`/`*.go`, compares it with the manifest's `source` line, and asserts the stale-message names the rebuild command |
| Offline freshness test — **per-binary-hash + Go-version** half (REQ-1) | **not merged** — on `feature/beads-orch-7gh.21`; `tests/test_fake_bd.py` does not yet hash each committed binary or check the `go_version` line against `go.mod` |
| Fixture wiring that runs the native binary (`conftest` PATH injection, `ORCH_TEST_FAKE_BD` fallback) | **present** (beads-orch-7gh.10, commit `39b20a0`) — `conftest._native_bd_dir()` selects the per-platform binary, the `workspace` fixture puts its dir on PATH, and the suite **and** `orch` under test now execute it; the Python fallback still applies when no binary exists or `ORCH_TEST_FAKE_BD=python` |
| Parity test (native vs Python fake over a fixed command sequence) | **not merged** — on `feature/beads-orch-7gh.8` |
| Reviewer out-of-band rebuild-and-byte-compare as a mandatory review item (REQ-2) | **mostly present** (beads-orch-7gh.22) — the `docs/agents/tester.md` reviewer checklist and `CONTRIBUTING.md` mandate the out-of-band rebuild-and-byte-compare for `tests/fakes/bin/**`; **still missing:** both docs must call out the **source-unchanged-but-binary-changed red flag** (REQ-2 test case (b)) |
| Execution-time hash check in the fixture before PATH injection (REQ-4) | **not merged** — proposed by this ticket; `conftest` puts the binary on PATH without comparing it to `SOURCE.sha256`, so the manifest is documentation only at runtime |

**Consequence for this ticket (beads-orch-e2i):** the fixture wiring has merged (beads-orch-7gh.10), so the committed native binary is **now executed** by `pytest` on every contributor and CI machine that runs the suite, and on the gate host (the agent worktree on the dispatcher). The R-1 ACE exposure is therefore **live, not latent**. A source-hash freshness test now runs and the reviewer rebuild is now documented (REQ-2), but neither closes the sharp case: the source-hash check is a no-op for a source-preserving swap, and the per-binary-hash check (REQ-1) that would catch a *lone* swap is still unmerged (`feature/beads-orch-7gh.21`). So at execution time **no automated check ties a committed binary to its source**, and `conftest` injects the binary onto PATH without verifying its hash against `SOURCE.sha256`. Integrity rests on PR review plus the now-documented — but still manual and skippable — reviewer rebuild. This ticket adds **REQ-4** (a fail-closed execution-time hash check in the fixture) and keeps REQ-1/REQ-3 on the critical path.

## Trust boundaries

| Zone | Contents | Trust |
|---|---|---|
| Operator | `orch.toml`, plugins, the installed package, `bd`, git | trusted |
| Reviewed repo content | bundled prompts, role notes, ADRs, AGENTS.md (merged after review) | trusted as far as review goes |
| Agent output | result files, ticket text written by agents, `bd remember` entries, answers by agents | **untrusted** |
| Agent input | everything agents read: code, issues, untrusted project data | **untrusted** |

The committed test fakes under `tests/fakes/bin/**` are executables that live in the **Reviewed repo content** zone, so they are trusted only as far as review goes. A reviewer cannot read an opaque binary the way they read source. Two things are meant to make the binary reviewable through its readable source:

- the **reproducible build** — the Go toolchain is pinned in `tests/fakes/bd-go/go.mod` (the `go` and `toolchain` lines), and `build.py` builds with `CGO_ENABLED=0 … -trimpath -buildvcs=false -ldflags="-s -w"`, so the same source and the same toolchain produce byte-identical binaries;
- the **source-hash manifest** `tests/fakes/bin/SOURCE.sha256`, which records the SHA-256 over `go.mod` and the `*.go` files, the Go version used, and the SHA-256 of each committed binary.

**What this actually verifies matters.** The freshness test (design Decision 6; its source-hash half is now merged in `tests/test_fake_bd.py` — see *Implementation status*) recomputes the *source* hash in Python and compares it with the manifest. It confirms that the committed source still matches the recorded source hash. It does **not** rebuild, and on its own it does **not** prove that a committed binary is the genuine output of compiling that source. The per-binary hashes are written into the same committed manifest by the same `build.py` run, so they are *self-attested*: whoever can change a binary can change its recorded hash in the same commit. The only control that ties a committed binary to its source is a human reviewer performing the reproducible rebuild out of band and comparing the result against the committed bytes (or the manifest's per-binary hashes). See the STRIDE table, requirements REQ-1/REQ-2/REQ-3 and risk R-1 below.

**The source-unchanged swap is the sharp case (beads-orch-ca6).** Treat `tests/fakes/bin/**` as a **trusted executable store** whose integrity, *when the Go source is unchanged*, rests on **manual review of the manifest's per-binary hashes — not on any automated test**:

- The source-hash half of the freshness test is, by construction, a **no-op** for a source-preserving swap: an attacker who replaces a binary without touching `main.go`/`go.mod` leaves the source hash identical, so that check passes with nothing to see.
- The per-binary-hash half (REQ-1) only catches a swap in which the attacker *forgot* to also edit the manifest. Because the manifest is self-attested, an attacker who edits the binary **and** its recorded hash in the same commit passes REQ-1 too.
- What remains is a human reviewer noticing that a **binary's recorded hash changed while the source hash did not** — a combination that a reproducible build should never produce legitimately — and then resolving it with an out-of-band rebuild (REQ-2). No offline (Go-less) `pytest` check can detect this swap, because detecting it requires re-deriving the bytes from source, which needs the Go toolchain the offline suite deliberately does not use. The only way to *automate* the catch is a Go-available CI rebuild-and-compare job (**REQ-3**).

## Data flow diagram — test-fake binaries

This refines this repo's part of the system DFD for the one flow this threat touches: how the committed native fake `bd` is built, stored, verified and executed. All data here is test-only, non-sensitive (**TLP:CLEAR**); the property that matters is **integrity** of executable code crossing into the test trust boundary, not confidentiality.

```mermaid
flowchart LR
  subgraph OOB["Out-of-band build (developer host · trusted as far as review goes)"]
    DEV[/"Fake maintainer (architect/dev)"/]
    BUILD["build.py -> go build (pinned toolchain, -trimpath)"]
  end

  subgraph REPO["Reviewed repo content (git · trusted as far as review goes)"]
    SRC[("bd-go source: main.go, go.mod")]
    BIN[("Committed binaries: tests/fakes/bin/&lt;goos&gt;-&lt;goarch&gt;/bd[.exe]")]
    MAN[("SOURCE.sha256: source hash, Go version, per-binary hashes")]
    REV[/"PR reviewer"/]
  end

  subgraph TEST["Test trust boundary (test host / agent worktree · developer rights)"]
    FIX["conftest fixture: PATH injection of bin dir"]
    EXEC["Executed fake bd (native process)"]
    FRESH["Freshness test (Python, no Go)"]
    PAR["Parity test"]
    CALLER["orch under test / fake agent / Workspace.bd"]
    DB[("BEADS_DIR/db.json (per test)")]
  end

  subgraph CIZONE["CI integrity job (Go available · REQ-3, proposed)"]
    CI["CI rebuild + byte-compare vs committed BIN/MAN"]
  end

  DEV -->|"edits source code"| SRC
  BUILD -->|"reads"| SRC
  BUILD -->|"writes executable code"| BIN
  BUILD -->|"writes hashes + Go version"| MAN

  REV -.->|"reads (readable)"| SRC
  REV -.->|"reads (opaque)"| BIN
  REV -->|"reviews per-binary hash vs source change (manual)"| MAN
  REV ==>|"REQ-2: out-of-band rebuild + byte-compare"| BIN

  FIX -->|"merged: puts bin dir on PATH"| EXEC
  CALLER -->|"merged: spawns native 'bd', sets BEADS_DIR"| EXEC
  EXEC <-->|"test DB (JSON)"| DB

  FRESH -->|"merged: recompute source hash, compare (no-op if source unchanged)"| MAN
  FRESH -. "REQ-1 (not merged): compare committed binary hash (defeated by same-commit manifest edit)" .-> BIN
  FIX -. "REQ-4 (proposed): verify binary hash vs manifest before PATH, else fall back to python" .-> MAN
  SRC -. "rebuild input" .-> CI
  CI -. "REQ-3 (proposed): CI rebuild + byte-compare (Go available)" .-> BIN
  PAR -. "designed (not merged): run + compare vs python bd" .-> EXEC
```

(Solid edges are **merged**: the `FIX`/`CALLER → EXEC` execution path and the `FRESH → MAN` source-hash check landed with beads-orch-7gh.10. Dashed edges are **not merged**: REQ-1's per-binary check and the parity test (`PAR`) are on feature branches; `CI` (REQ-3) and the `FIX → MAN` REQ-4 execution-time check are proposed. `CI` was added for REQ-3 by beads-orch-ca6; the `FIX → MAN` REQ-4 edge is added by this ticket.)

Trust-boundary crossing of interest: `BIN` is produced on a developer host, stored in git, then (now that the fixture is wired, beads-orch-7gh.10) **executed with the developer's full rights** inside the test trust boundary (the gate runs in agent worktrees on the dispatcher host). Nothing between the build and the execution re-derives the binary from its source automatically, and `conftest` injects it onto PATH without a hash check (REQ-4 proposed). For a **source-preserving** swap the `FRESH --> MAN` source-hash edge sees nothing and the `FRESH -.-> BIN` per-binary edge is defeated by a same-commit manifest edit; the integrity of `BIN` then rests entirely on the manual `REV --> MAN` review and the out-of-band `REV ==> BIN` rebuild, or — if adopted — the automated `CI -.-> BIN` rebuild (REQ-3).

## STRIDE — test-fake binaries

Scope: the committed binaries store `BIN`, the manifest `MAN`, the executed process `EXEC`, and the build/exec flows. Categories that do not apply are justified. `EXEC`'s **Spoofing of `bd`** is by design — standing in for the real `bd` is the fake's purpose — so it is listed only where the *substitution of the artefact* (a different binary than the reviewed source implies) is the threat.

| Element | Cat. | Threat | Existing control | Gap / residual → risk |
|---|---|---|---|---|
| `BIN` (store) | **T** | A committed binary is swapped for one that behaves identically under test but carries extra code, **while the Go source is left unchanged** | reproducible build; `.gitattributes tests/fakes/bin/** binary` so a change shows as a binary diff in review; per-binary hashes in `MAN` reviewed manually | the source-hash freshness test now runs but is a no-op for a source-preserving swap; the per-binary check (**REQ-1**) is **not merged** (`feature/beads-orch-7gh.21`) and even merged is defeated by a same-commit manifest edit; `conftest` executes the binary **without** an execution-time hash check (**REQ-4** proposed); the only ties are manual manifest review + reviewer rebuild (**REQ-2**) or an automated CI rebuild (**REQ-3**) → **R-1** |
| `BIN` (store) | **S** | A binary is placed at a `<goos>-<goarch>` path it did not legitimately build for, or a path is added for a new target | fixture resolves exactly one path from `platform.system()/machine()`; review of added paths | same as T → **R-1** |
| `BIN` (store) | **R** | Who built/committed a binary is deniable | git history + authored commit; `MAN` records the Go version | binary diffs are opaque, so attribution of *content* is weak → **R-1** |
| `BIN` (store) | **I** | Confidentiality of the binary | n/a | **Does not apply** — binaries are public test fixtures (TLP:CLEAR) |
| `BIN` (store) | **D** | A missing/corrupt binary for the host | fixture falls back to the Python fake when no binary exists or `ORCH_TEST_FAKE_BD=python`; parity test skips cleanly | availability loss is at most "tests run slower" → accepted |
| `MAN` (store) | **T/I** | Manifest edited so a tampered binary's recorded hash matches | committed under review; source hash still pins the source | self-attested: an attacker editing `BIN` edits its hash in the same commit; **REQ-1** forces that extra edit (so a lone binary swap is caught) but a source-preserving binary+manifest edit passes it — the manifest-hash-changed-but-source-hash-didn't combination is only caught by manual review + **REQ-2**/**REQ-3** → **R-1** |
| `EXEC` (process) | **T** | The running fake behaves differently from the reviewed source | parity test vs the Python reference (**not merged**, `feature/beads-orch-7gh.8`) | parity, once merged, only exercises a fixed command sequence; hidden off-path behaviour is not covered → **R-1** |
| `EXEC` (process) | **E** | The fake does more than a fake `bd` should (network, filesystem beyond `BEADS_DIR`) | design limits the *legitimate* fake to `BEADS_DIR`; container/VM deployment bounds blast radius | "no network / no fs beyond `BEADS_DIR`" is a convention of the honest fake, **not an enforced sandbox** — a tampered binary can ignore it → **R-1** (residual on deployment) |
| `EXEC` (process) | **S, R, I, D** | — | — | **Spoofing `bd` is by design** (covered under `BIN`/S for artefact substitution); repudiation, info-disclosure and DoS of a short-lived local test subprocess carry no material loss |
| `BIN → FIX → EXEC` (flow) | **T** | PATH entry points at a directory other than the reviewed `bin/`, or an unverified binary is injected onto PATH | fixture builds PATH deterministically: launcher dir, then the repo `bin` dir used in place (never copied), then original PATH | the directory is chosen deterministically, but the binary's **content** is not hash-checked before PATH injection — **REQ-4** (proposed) would verify it against `MAN` at this crossing and fall back to the Python fake on mismatch; low once the bin contents are trusted → folds into **R-1** |
| `BUILD → BIN/MAN` (flow) | **T/I** | A compromised build host emits a bad binary while recording a plausible manifest | out-of-band, human-run build; reviewer rebuild re-derives independently (**REQ-2**) | the build host is trusted-as-reviewed; divergence is caught only by an independent rebuild → **R-1** |

## Security requirements

System derivation: these refine the system requirement that **test tooling must not expand the dispatcher's trust surface** and that the **integrity of the reviewed-content boundary is verifiable** (system DFD, test trust boundary; confirm the exact `SREQ-*` against the system security model). They also follow the non-negotiables in AGENTS.md ("Tests are offline"; committed fakes are "trusted only as far as review goes").

| ID | Requirement | Security test case | Blocks release |
|---|---|---|---|
| **REQ-1** | The freshness test MUST, using only Python (no Go toolchain), verify that the SHA-256 of **each committed binary** under `tests/fakes/bin/**` equals the per-binary hash recorded in `SOURCE.sha256`, in addition to the source-hash check designed in `native-fake-bd` task 2.4. On any mismatch it MUST fail and name `python tests/fakes/bd-go/build.py`. It MUST also assert that the manifest's recorded Go version matches the `toolchain` line in `tests/fakes/bd-go/go.mod`. | (a) Flip one byte of a committed binary → freshness test fails naming the rebuild command. (b) Unchanged source and binaries → passes. (c) Edit the `toolchain` line in `go.mod` without rebuilding → fails. This closes *accidental* binary⇄manifest drift and forces any **lone** binary swap to also edit the committed manifest (observable in review), but does **not** catch a source-preserving binary+manifest edit and does **not** by itself prove binary⇄source correspondence — see REQ-2/REQ-3. | Yes |
| **REQ-2** | Any change that adds or modifies a file under `tests/fakes/bin/**` (including `SOURCE.sha256`) MUST be accompanied by a reviewer's **out-of-band reproducible rebuild** with the toolchain pinned in `tests/fakes/bd-go/go.mod` (`python tests/fakes/bd-go/build.py`), and the reviewer MUST confirm the rebuilt binaries are byte-identical to the committed ones (equivalently, match the per-binary hashes in `SOURCE.sha256`). This reproducible rebuild is the **only** control that a committed binary is the genuine output of the committed source, and the **only** control that catches a source-preserving swap. The step MUST be documented as a mandatory review item in `docs/agents/tester.md` (reviewer checklist) and in `CONTRIBUTING.md` next to the build command; the checklist MUST call out that a **changed per-binary hash with an unchanged source hash is a red flag** requiring the rebuild. | (a) `build.py` run twice in a row produces byte-identical binaries and manifest (determinism, design task 2.2). (b) The reviewer checklist in `docs/agents/tester.md` and the `CONTRIBUTING.md` build section both name the rebuild-and-compare step for `tests/fakes/bin/**` **and** the source-unchanged-but-binary-changed red flag. (c) `SOURCE.sha256` records the exact Go version so the reviewer can reproduce it. | Yes (process control) |
| **REQ-3** | To make the binary⇄source tie **automatic** rather than a manual reviewer step, a CI job (where the pinned Go toolchain is available — separate from the offline `pytest` gate, which stays Go-less per the "Tests are offline" non-negotiable) SHOULD reproducibly rebuild all `tests/fakes/bin/**` targets and fail if any rebuilt binary is not byte-identical to the committed one, or if the manifest's per-binary hashes or Go version do not match. This is the only control that catches a **source-preserving** binary swap without relying on a human. | (a) On an unmodified tree the CI job rebuilds and matches every committed binary and the manifest → passes. (b) Replace one committed binary (and edit its manifest hash to match) **without** touching the Go source → the job fails on the byte-compare, where REQ-1 and the source-hash check both pass. (c) The job runs outside `pytest` and is not required for the offline Go-less gate. | No (recommended; raises assurance, requires Go in CI) |
| **REQ-4** | The test fixture SHOULD, before putting a native-binary directory on PATH (`conftest._native_bd_dir`/the `workspace` fixture), compute the SHA-256 of the binary it is about to select and compare it with that binary's per-binary hash in `tests/fakes/bin/SOURCE.sha256`; on a mismatch, a missing manifest entry, or an unreadable manifest it MUST **fail closed** — skip the native binary and fall back to the Python fake — rather than execute an unverified binary. This gives an **execution-time** integrity check so the committed manifest is not merely documentation at runtime: it catches accidental corruption (partial checkout, LFS smudge failure, bit-rot) and any **lone** binary swap at the point of use, before the binary runs. It MUST NOT be presented as a defence against a **source-preserving** swap: because the manifest is self-attested, an attacker who edits the binary and its recorded hash in the same commit passes this check too — that case still needs REQ-2/REQ-3. It needs no Go toolchain, so it stays inside the offline gate. | (a) Flip one byte of the selected committed binary → the fixture falls back to the Python fake (native binary never executed) and the suite still runs. (b) Unchanged tree → the native binary is selected and executed as today. (c) Delete the selected binary's `binary …` line from `SOURCE.sha256` → fall back to the Python fake. | No (recommended; defence-in-depth, no Go needed) |

REQ-1's **source-hash** half is merged (`tests/test_fake_bd.py`); its **per-binary-hash + Go-version** half is on `feature/beads-orch-7gh.21` (not merged). REQ-2 is documented in `docs/agents/tester.md` and `CONTRIBUTING.md`, except the **source-unchanged-but-binary-changed red flag** required by its test case (b) — add it to both docs. REQ-3 (CI rebuild) was identified by beads-orch-ca6 and is still unadopted. **REQ-4 is new** work identified by this ticket (fail-closed execution-time hash check in the fixture) and is listed in `.orch-result.json`.

## Risk register

| ID | Risk | Likelihood | Impact | Score | Treatment | Measures | Requirement | Status | Residual |
|---|---|---|---|---|---|---|---|---|---|
| **R-1** | A tampered or substituted committed fake-`bd` binary (`tests/fakes/bin/<goos>-<goarch>/bd[.exe]`) is executed directly from the repo by the test fixture (PATH injection), running arbitrary code in the test trust boundary. T/S within that boundary. The sharp sub-case is a **source-preserving** swap: a binary changed without touching the Go source (beads-orch-ca6). | Low (2) — a malicious binary must pass PR review; binaries are produced by a human build step, not by dispatched agents (agents write no production code and do not rebuild the fakes) | High (4) — arbitrary code execution with the developer's rights on every machine that runs the suite, and on the gate host (agent worktree on the dispatcher), bounded only by the container/VM deployment assumption; the fake's "no network / no fs beyond `BEADS_DIR`" is convention, not an enforced sandbox | **8** (medium) | Mitigate | reproducible build (pinned toolchain, `-trimpath`, `CGO_ENABLED=0`); source + per-binary hashes in `SOURCE.sha256`; freshness test extended to check committed-binary hashes and the Go version (**REQ-1**); mandatory reviewer rebuild-and-compare, with the source-unchanged-but-binary-changed red flag, for `tests/fakes/bin/**` changes (**REQ-2**); optional automated CI rebuild-and-compare (**REQ-3**); optional fail-closed execution-time hash check in the fixture (**REQ-4**); `.gitattributes … binary` surfaces changes as binary diffs; container/VM deployment bounds blast radius | REQ-1, REQ-2, REQ-3, REQ-4 | **Open — exposure is now live.** `conftest.py` (beads-orch-7gh.10, commit `39b20a0`) selects the per-platform native binary, puts its dir on PATH, and the suite **and** `orch` under test now execute it on every contributor/CI machine and on the gate host. Merged controls: the **source-hash** freshness test (`tests/test_fake_bd.py`) and the documented reviewer rebuild (REQ-2, in `docs/agents/tester.md` + `CONTRIBUTING.md`). **Not merged:** the per-binary-hash + Go-version check (REQ-1, `feature/beads-orch-7gh.21`), the parity test (`feature/beads-orch-7gh.8`), any CI rebuild (REQ-3), and any execution-time fixture hash check (REQ-4, proposed here). So at execution time no automated check ties a committed binary to its source. | Low–medium. The source-hash check is a no-op for a **source-preserving** swap and REQ-1's per-binary check (once merged) is defeated by a same-commit manifest edit; `conftest` runs the binary with **no** hash check today (REQ-4 would add a fail-closed one, but it too is defeated by a same-commit manifest edit). The only catches for the sharp case are manual manifest review + REQ-2's rebuild (a **manual** step a merge can skip, whose **red-flag** call-out is not yet in the docs) or REQ-3's automated rebuild (needs Go in CI, not adopted). The residual (reviewer skips the rebuild; a tampered honest-looking binary ignores the `BEADS_DIR`-only convention) is bounded by the container/VM deployment assumption. Score 8 < 12, treated here (not accepted); now that the binary actually executes, **prefer adopting REQ-3** and make REQ-2 (with its red flag) a blocking review item. |

## Main threats and current controls

| Threat | Control | Residual risk |
|---|---|---|
| A manipulated agent writes a result that makes the dispatcher do something harmful | the result file is JSON data, only known fields are used, values never become code or arguments | low |
| A `TEST:` line in an agent-written ticket runs an arbitrary command in the dispatcher's context | **accepted**: the gate is a shell command by design. Mitigated by running the dispatcher in a container/VM, by planners being the strongest model, and by the gate running in the ticket's worktree | medium — accepted, documented in the README of every workspace |
| Prompt injection via memories or ticket text | memories are injected as labelled, subordinate notes; reviewers never change code (reset after review); merges need approval | medium |
| Unreviewed code reaches a base branch | `--no-ff` merge only after review and, where configured, `orch approve`; the gate runs again after merging the base branch | low |
| Something gets published | the dispatcher never pushes or tags; agents are told so in every prompt | low |
| A plugin breaks or subverts the loop | plugins are operator-owned configuration; hook failures are caught | accepted (trusted zone) |
| Agents use the Bash tool to do anything the user can | run the dispatcher in a container or VM with only the workspace mounted | depends on the deployment |
| A committed fake `bd` binary hides code a reviewer cannot read, or is swapped for a tampered one **without touching the Go source** | reproducible build (pinned Go toolchain in `go.mod`, `-trimpath`); source **and** per-binary hashes in `tests/fakes/bin/SOURCE.sha256`. **Note:** the binary is **now executed by the suite** (beads-orch-7gh.10); only the **source-hash** freshness test runs today, the per-binary check (REQ-1) is not merged, and `conftest` injects the binary onto PATH with no execution-time hash check (REQ-4 proposed). The source-hash check is a no-op for a source-preserving swap, and REQ-1's per-binary check is defeated by a same-commit manifest edit. The binary⇄source tie needs the reviewer rebuild (REQ-2) or an automated CI rebuild (REQ-3); manual review of the per-binary manifest hashes is the only line until then. See the STRIDE table and R-1. | medium until REQ-1 lands and REQ-2's rebuild + red flag are enforced (REQ-3/REQ-4 for automation) — relies on a manual reviewer rebuild; then low |
| The Python and native fakes drift apart | the parity test (**not yet merged**, `feature/beads-orch-7gh.8`) runs a fixed command sequence against both and compares exit codes, parsed output and parsed `db.json` | low once merged (but parity only covers the fixed sequence, not off-path behaviour — see R-1) |
| Endpoint security quarantines the committed `.exe` | a single stable committed path (better for reputation caches than a per-test temp copy) plus the `ORCH_TEST_FAKE_BD=python` fallback and an IT exclusion | accepted |

The fake `bd` runs as a subprocess only inside the test harness, with the developer's own rights. An **honest** fake has no network access and no filesystem access beyond `BEADS_DIR`, and it never runs when the dispatcher runs against real repos, so it does not change the dispatcher's runtime trust surface. That boundary is a property of the reviewed source, not an enforced sandbox: a *tampered* committed binary could ignore it, which is why R-1 tracks the integrity of the committed artefact rather than the behaviour of the honest one.
