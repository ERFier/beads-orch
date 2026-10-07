# Threat model (initial)

Status: Draft · to be completed by the security architect as DFD, STRIDE table, requirements and risk register. The sections below are complete for the **committed test-fake binaries** (`tests/fakes/bin/**`); the rest of the model is still a control summary.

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

**What this actually verifies matters.** The automated freshness test (design Decision 6) recomputes the *source* hash in Python and compares it with the manifest. It confirms that the committed source still matches the recorded source hash. It does **not** rebuild, and on its own it does **not** prove that a committed binary is the genuine output of compiling that source. The per-binary hashes are written into the same committed manifest by the same `build.py` run, so they are *self-attested*: whoever can change a binary can change its recorded hash in the same commit. The only control that ties a committed binary to its source is a human reviewer performing the reproducible rebuild out of band and comparing the result against the committed bytes (or the manifest's per-binary hashes). See the STRIDE table, requirements REQ-1/REQ-2 and risk R-1 below.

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

  DEV -->|"edits source code"| SRC
  BUILD -->|"reads"| SRC
  BUILD -->|"writes executable code"| BIN
  BUILD -->|"writes hashes + Go version"| MAN

  REV -.->|"reads (readable)"| SRC
  REV -.->|"reads (opaque)"| BIN
  REV ==>|"REQ-2: out-of-band rebuild + byte-compare"| BIN

  FIX -->|"puts bin dir on PATH"| EXEC
  CALLER -->|"spawns 'bd' by name, sets BEADS_DIR"| EXEC
  EXEC <-->|"test DB (JSON)"| DB

  FRESH -->|"recompute source hash, compare"| MAN
  FRESH -.->|"REQ-1: compare committed binary hash"| BIN
  PAR -->|"run + compare vs python bd"| EXEC
```

Trust-boundary crossing of interest: `BIN` is produced on a developer host, stored in git, then **executed with the developer's full rights** inside the test trust boundary (the gate runs in agent worktrees on the dispatcher host). Nothing between the build and the execution re-derives the binary from its source automatically; the dashed `FRESH -.-> BIN` and bold `REV ==> BIN` edges are the controls this ticket is about.

## STRIDE — test-fake binaries

Scope: the committed binaries store `BIN`, the manifest `MAN`, the executed process `EXEC`, and the build/exec flows. Categories that do not apply are justified. `EXEC`'s **Spoofing of `bd`** is by design — standing in for the real `bd` is the fake's purpose — so it is listed only where the *substitution of the artefact* (a different binary than the reviewed source implies) is the threat.

| Element | Cat. | Threat | Existing control | Gap / residual → risk |
|---|---|---|---|---|
| `BIN` (store) | **T** | A committed binary is swapped for one that behaves identically under test but carries extra code | reproducible build; `.gitattributes tests/fakes/bin/** binary` so a change shows as a binary diff in review; per-binary hashes in `MAN` | freshness test checks source hash only; binary-hash check not enforced (**REQ-1**); true binary⇄source tie needs reviewer rebuild (**REQ-2**) → **R-1** |
| `BIN` (store) | **S** | A binary is placed at a `<goos>-<goarch>` path it did not legitimately build for, or a path is added for a new target | fixture resolves exactly one path from `platform.system()/machine()`; review of added paths | same as T → **R-1** |
| `BIN` (store) | **R** | Who built/committed a binary is deniable | git history + authored commit; `MAN` records the Go version | binary diffs are opaque, so attribution of *content* is weak → **R-1** |
| `BIN` (store) | **I** | Confidentiality of the binary | n/a | **Does not apply** — binaries are public test fixtures (TLP:CLEAR) |
| `BIN` (store) | **D** | A missing/corrupt binary for the host | fixture falls back to the Python fake when no binary exists or `ORCH_TEST_FAKE_BD=python`; parity test skips cleanly | availability loss is at most "tests run slower" → accepted |
| `MAN` (store) | **T/I** | Manifest edited so a tampered binary's recorded hash matches | committed under review; source hash still pins the source | self-attested: an attacker editing `BIN` edits its hash in the same commit; **REQ-1** forces that extra edit, **REQ-2** catches it → **R-1** |
| `EXEC` (process) | **T** | The running fake behaves differently from the reviewed source | parity test vs the Python reference | parity only exercises a fixed command sequence; hidden off-path behaviour is not covered → **R-1** |
| `EXEC` (process) | **E** | The fake does more than a fake `bd` should (network, filesystem beyond `BEADS_DIR`) | design limits the *legitimate* fake to `BEADS_DIR`; container/VM deployment bounds blast radius | "no network / no fs beyond `BEADS_DIR`" is a convention of the honest fake, **not an enforced sandbox** — a tampered binary can ignore it → **R-1** (residual on deployment) |
| `EXEC` (process) | **S, R, I, D** | — | — | **Spoofing `bd` is by design** (covered under `BIN`/S for artefact substitution); repudiation, info-disclosure and DoS of a short-lived local test subprocess carry no material loss |
| `BIN → FIX → EXEC` (flow) | **T** | PATH entry points at a directory other than the reviewed `bin/` | fixture builds PATH deterministically: launcher dir, then the repo `bin` dir used in place (never copied), then original PATH | low once the bin contents are trusted → folds into **R-1** |
| `BUILD → BIN/MAN` (flow) | **T/I** | A compromised build host emits a bad binary while recording a plausible manifest | out-of-band, human-run build; reviewer rebuild re-derives independently (**REQ-2**) | the build host is trusted-as-reviewed; divergence is caught only by an independent rebuild → **R-1** |

## Security requirements

System derivation: these refine the system requirement that **test tooling must not expand the dispatcher's trust surface** and that the **integrity of the reviewed-content boundary is verifiable** (system DFD, test trust boundary; confirm the exact `SREQ-*` against the system security model). They also follow the non-negotiables in AGENTS.md ("Tests are offline"; committed fakes are "trusted only as far as review goes").

| ID | Requirement | Security test case | Blocks release |
|---|---|---|---|
| **REQ-1** | The freshness test MUST, using only Python (no Go toolchain), verify that the SHA-256 of **each committed binary** under `tests/fakes/bin/**` equals the per-binary hash recorded in `SOURCE.sha256`, in addition to the existing source-hash check. On any mismatch it MUST fail and name `python tests/fakes/bd-go/build.py`. It MUST also assert that the manifest's recorded Go version matches the `toolchain` line in `tests/fakes/bd-go/go.mod`. | (a) Flip one byte of a committed binary → freshness test fails naming the rebuild command. (b) Unchanged source and binaries → passes. (c) Edit the `toolchain` line in `go.mod` without rebuilding → fails. This closes *accidental* binary⇄manifest drift and forces any binary swap to also edit the committed manifest (observable in review), but does **not** by itself prove binary⇄source correspondence — see REQ-2. | Yes |
| **REQ-2** | Any change that adds or modifies a file under `tests/fakes/bin/**` (including `SOURCE.sha256`) MUST be accompanied by a reviewer's **out-of-band reproducible rebuild** with the toolchain pinned in `tests/fakes/bd-go/go.mod` (`python tests/fakes/bd-go/build.py`), and the reviewer MUST confirm the rebuilt binaries are byte-identical to the committed ones (equivalently, match the per-binary hashes in `SOURCE.sha256`). This reproducible rebuild is the **only** control that a committed binary is the genuine output of the committed source. The step MUST be documented as a mandatory review item in `docs/agents/tester.md` (reviewer checklist) and in `CONTRIBUTING.md` next to the build command. | (a) `build.py` run twice in a row produces byte-identical binaries and manifest (determinism, design task 2.2). (b) The reviewer checklist in `docs/agents/tester.md` and the `CONTRIBUTING.md` build section both name the rebuild-and-compare step for `tests/fakes/bin/**`. (c) `SOURCE.sha256` records the exact Go version so the reviewer can reproduce it. | Yes (process control) |

Both requirements need new implementation work and are listed in `.orch-result.json`.

## Risk register

| ID | Risk | Likelihood | Impact | Score | Treatment | Measures | Requirement | Status | Residual |
|---|---|---|---|---|---|---|---|---|---|
| **R-1** | A tampered or substituted committed fake-`bd` binary (`tests/fakes/bin/<goos>-<goarch>/bd[.exe]`) is executed directly from the repo by the test fixture (PATH injection), running arbitrary code in the test trust boundary. T/S within that boundary. | Low (2) — a malicious binary must pass PR review; binaries are produced by a human build step, not by dispatched agents (agents write no production code and do not rebuild the fakes) | High (4) — arbitrary code execution with the developer's rights on every machine that runs the suite, and on the gate host (agent worktree on the dispatcher), bounded only by the container/VM deployment assumption; the fake's "no network / no fs beyond `BEADS_DIR`" is convention, not an enforced sandbox | **8** (medium) | Mitigate | reproducible build (pinned toolchain, `-trimpath`, `CGO_ENABLED=0`); source + per-binary hashes in `SOURCE.sha256`; freshness test extended to check committed-binary hashes and the Go version (**REQ-1**); mandatory reviewer rebuild-and-compare for `tests/fakes/bin/**` changes (**REQ-2**); `.gitattributes … binary` surfaces changes as binary diffs; container/VM deployment bounds blast radius | REQ-1, REQ-2 | **Open** — the `native-fake-bd` change is pending; the freshness test as designed (tasks.md 2.4) checks the source hash only, and no reviewer-rebuild step is documented | Low–medium. REQ-1 forces an attacker to also edit the committed manifest; REQ-2's rebuild is the only check of binary⇄source and is a **manual** reviewer step — a merge of a `bin/**` change without it re-opens the gap. The remaining residual (reviewer skips the rebuild; a tampered honest-looking binary ignores the `BEADS_DIR`-only convention) is bounded by the container/VM deployment assumption. Score 8 < 12, treated here (not accepted); revisit if REQ-2 cannot be made a blocking review item. |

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
| A committed fake `bd` binary hides code a reviewer cannot read, or is swapped for a tampered one | reproducible build (pinned Go toolchain in `go.mod`, `-trimpath`); source **and** per-binary hashes in `tests/fakes/bin/SOURCE.sha256`. **Note:** the freshness test today checks the **source** hash only — it does not rebuild and does not prove the committed binary is the genuine output of that source. The binary⇄source tie needs the reviewer rebuild (REQ-2); the binary-hash check needs REQ-1. See the STRIDE table and R-1. | medium until REQ-1/REQ-2 land — relies on a manual reviewer rebuild; then low |
| The Python and native fakes drift apart | the parity test runs a fixed command sequence against both and compares exit codes, parsed output and parsed `db.json` | low (but parity only covers the fixed sequence, not off-path behaviour — see R-1) |
| Endpoint security quarantines the committed `.exe` | a single stable committed path (better for reputation caches than a per-test temp copy) plus the `ORCH_TEST_FAKE_BD=python` fallback and an IT exclusion | accepted |

The fake `bd` runs as a subprocess only inside the test harness, with the developer's own rights. An **honest** fake has no network access and no filesystem access beyond `BEADS_DIR`, and it never runs when the dispatcher runs against real repos, so it does not change the dispatcher's runtime trust surface. That boundary is a property of the reviewed source, not an enforced sandbox: a *tampered* committed binary could ignore it, which is why R-1 tracks the integrity of the committed artefact rather than the behaviour of the honest one.
