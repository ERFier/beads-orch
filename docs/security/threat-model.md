# Threat model (initial)

Status: Draft · to be completed by the security architect as DFD, STRIDE table, requirements and risk register. The sections below are complete for the **committed test-fake binaries** (`tests/fakes/bin/**`); the rest of the model is still a control summary.

### Implementation status of the test-fake controls (as of beads-orch-ca6)

The `native-fake-bd` change is **partly landed**, so the model below distinguishes *designed* controls from *present* ones:

| Control | State |
|---|---|
| Committed binaries + `SOURCE.sha256` (source hash, Go version, **per-binary hashes**) | **present** — `tests/fakes/bin/**`, committed with `100755` on the Unix binaries |
| Reproducible build (`build.py`, pinned toolchain, `-trimpath`) | **present** |
| `.gitattributes tests/fakes/bin/** binary` (changes show as binary diffs) | **present** |
| Offline freshness test (compare source hash, **and** per-binary hashes, with the manifest) | **not merged** — `tests/test_fake_bd.py` does not exist; `test_build_script.py` only exercises `build.py` determinism and the missing-`go` path, and needs Go |
| Fixture wiring that runs the native binary (`conftest` PATH injection, `ORCH_TEST_FAKE_BD` fallback) | **not merged** — `conftest.py` still resolves `bd` to the Python fake only, so the committed binaries are **not yet executed by the suite or by `orch` under test** |
| Reviewer out-of-band rebuild-and-byte-compare as a mandatory review item (REQ-2) | **not documented** — `docs/agents/tester.md`/`CONTRIBUTING.md` name the *rebuild-when-you-change-the-fake* command but not a review-gate rebuild-and-compare |

**Consequence for this ticket:** today the committed binaries are inert data that *no automated check validates*. Their only integrity control is **PR review** — a human noticing the binary diff and the changed manifest lines. The ACE exposure in R-1 becomes live once the fixture wiring merges; the review it rests on does not become any stronger then, which is the gap this model names.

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

**What this actually verifies matters.** The *designed* freshness test (design Decision 6; not yet merged — see *Implementation status*) recomputes the *source* hash in Python and compares it with the manifest. It confirms that the committed source still matches the recorded source hash. It does **not** rebuild, and on its own it does **not** prove that a committed binary is the genuine output of compiling that source. The per-binary hashes are written into the same committed manifest by the same `build.py` run, so they are *self-attested*: whoever can change a binary can change its recorded hash in the same commit. The only control that ties a committed binary to its source is a human reviewer performing the reproducible rebuild out of band and comparing the result against the committed bytes (or the manifest's per-binary hashes). See the STRIDE table, requirements REQ-1/REQ-2/REQ-3 and risk R-1 below.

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

  FIX -. "designed: puts bin dir on PATH (not yet wired)" .-> EXEC
  CALLER -. "designed: spawns native 'bd', sets BEADS_DIR" .-> EXEC
  EXEC <-->|"test DB (JSON)"| DB

  FRESH -. "designed: recompute source hash, compare (no-op if source unchanged)" .-> MAN
  FRESH -. "REQ-1: compare committed binary hash (defeated by same-commit manifest edit)" .-> BIN
  SRC -. "rebuild input" .-> CI
  CI -. "REQ-3: CI rebuild + byte-compare (Go available)" .-> BIN
  PAR -. "designed: run + compare vs python bd" .-> EXEC
```

(`FRESH`, `PAR`, `CI` and the `FIX`/`CALLER → EXEC` edges are dashed because they are **designed, not yet merged** — see *Implementation status*. `CI` is a new node for REQ-3, added by this ticket.)

Trust-boundary crossing of interest: `BIN` is produced on a developer host, stored in git, then (once the fixture is wired) **executed with the developer's full rights** inside the test trust boundary (the gate runs in agent worktrees on the dispatcher host). Nothing between the build and the execution re-derives the binary from its source automatically. For a **source-preserving** swap the `FRESH -.-> MAN` source-hash edge sees nothing and the `FRESH -.-> BIN` per-binary edge is defeated by a same-commit manifest edit; the integrity of `BIN` then rests entirely on the manual `REV --> MAN` review and the out-of-band `REV ==> BIN` rebuild, or — if adopted — the automated `CI -.-> BIN` rebuild (REQ-3).

## STRIDE — test-fake binaries

Scope: the committed binaries store `BIN`, the manifest `MAN`, the executed process `EXEC`, and the build/exec flows. Categories that do not apply are justified. `EXEC`'s **Spoofing of `bd`** is by design — standing in for the real `bd` is the fake's purpose — so it is listed only where the *substitution of the artefact* (a different binary than the reviewed source implies) is the threat.

| Element | Cat. | Threat | Existing control | Gap / residual → risk |
|---|---|---|---|---|
| `BIN` (store) | **T** | A committed binary is swapped for one that behaves identically under test but carries extra code, **while the Go source is left unchanged** | reproducible build; `.gitattributes tests/fakes/bin/** binary` so a change shows as a binary diff in review; per-binary hashes in `MAN` reviewed manually | **no automated check validates this today** (freshness test not merged); even once merged the source-hash check is a no-op for a source-preserving swap and the per-binary check (**REQ-1**) is defeated by a same-commit manifest edit; the only ties are manual manifest review + reviewer rebuild (**REQ-2**) or an automated CI rebuild (**REQ-3**) → **R-1** |
| `BIN` (store) | **S** | A binary is placed at a `<goos>-<goarch>` path it did not legitimately build for, or a path is added for a new target | fixture resolves exactly one path from `platform.system()/machine()`; review of added paths | same as T → **R-1** |
| `BIN` (store) | **R** | Who built/committed a binary is deniable | git history + authored commit; `MAN` records the Go version | binary diffs are opaque, so attribution of *content* is weak → **R-1** |
| `BIN` (store) | **I** | Confidentiality of the binary | n/a | **Does not apply** — binaries are public test fixtures (TLP:CLEAR) |
| `BIN` (store) | **D** | A missing/corrupt binary for the host | fixture falls back to the Python fake when no binary exists or `ORCH_TEST_FAKE_BD=python`; parity test skips cleanly | availability loss is at most "tests run slower" → accepted |
| `MAN` (store) | **T/I** | Manifest edited so a tampered binary's recorded hash matches | committed under review; source hash still pins the source | self-attested: an attacker editing `BIN` edits its hash in the same commit; **REQ-1** forces that extra edit (so a lone binary swap is caught) but a source-preserving binary+manifest edit passes it — the manifest-hash-changed-but-source-hash-didn't combination is only caught by manual review + **REQ-2**/**REQ-3** → **R-1** |
| `EXEC` (process) | **T** | The running fake behaves differently from the reviewed source | parity test vs the Python reference | parity only exercises a fixed command sequence; hidden off-path behaviour is not covered → **R-1** |
| `EXEC` (process) | **E** | The fake does more than a fake `bd` should (network, filesystem beyond `BEADS_DIR`) | design limits the *legitimate* fake to `BEADS_DIR`; container/VM deployment bounds blast radius | "no network / no fs beyond `BEADS_DIR`" is a convention of the honest fake, **not an enforced sandbox** — a tampered binary can ignore it → **R-1** (residual on deployment) |
| `EXEC` (process) | **S, R, I, D** | — | — | **Spoofing `bd` is by design** (covered under `BIN`/S for artefact substitution); repudiation, info-disclosure and DoS of a short-lived local test subprocess carry no material loss |
| `BIN → FIX → EXEC` (flow) | **T** | PATH entry points at a directory other than the reviewed `bin/` | fixture builds PATH deterministically: launcher dir, then the repo `bin` dir used in place (never copied), then original PATH | low once the bin contents are trusted → folds into **R-1** |
| `BUILD → BIN/MAN` (flow) | **T/I** | A compromised build host emits a bad binary while recording a plausible manifest | out-of-band, human-run build; reviewer rebuild re-derives independently (**REQ-2**) | the build host is trusted-as-reviewed; divergence is caught only by an independent rebuild → **R-1** |

## Security requirements

System derivation: these refine the system requirement that **test tooling must not expand the dispatcher's trust surface** and that the **integrity of the reviewed-content boundary is verifiable** (system DFD, test trust boundary; confirm the exact `SREQ-*` against the system security model). They also follow the non-negotiables in AGENTS.md ("Tests are offline"; committed fakes are "trusted only as far as review goes").

| ID | Requirement | Security test case | Blocks release |
|---|---|---|---|
| **REQ-1** | The freshness test MUST, using only Python (no Go toolchain), verify that the SHA-256 of **each committed binary** under `tests/fakes/bin/**` equals the per-binary hash recorded in `SOURCE.sha256`, in addition to the source-hash check designed in `native-fake-bd` task 2.4. On any mismatch it MUST fail and name `python tests/fakes/bd-go/build.py`. It MUST also assert that the manifest's recorded Go version matches the `toolchain` line in `tests/fakes/bd-go/go.mod`. | (a) Flip one byte of a committed binary → freshness test fails naming the rebuild command. (b) Unchanged source and binaries → passes. (c) Edit the `toolchain` line in `go.mod` without rebuilding → fails. This closes *accidental* binary⇄manifest drift and forces any **lone** binary swap to also edit the committed manifest (observable in review), but does **not** catch a source-preserving binary+manifest edit and does **not** by itself prove binary⇄source correspondence — see REQ-2/REQ-3. | Yes |
| **REQ-2** | Any change that adds or modifies a file under `tests/fakes/bin/**` (including `SOURCE.sha256`) MUST be accompanied by a reviewer's **out-of-band reproducible rebuild** with the toolchain pinned in `tests/fakes/bd-go/go.mod` (`python tests/fakes/bd-go/build.py`), and the reviewer MUST confirm the rebuilt binaries are byte-identical to the committed ones (equivalently, match the per-binary hashes in `SOURCE.sha256`). This reproducible rebuild is the **only** control that a committed binary is the genuine output of the committed source, and the **only** control that catches a source-preserving swap. The step MUST be documented as a mandatory review item in `docs/agents/tester.md` (reviewer checklist) and in `CONTRIBUTING.md` next to the build command; the checklist MUST call out that a **changed per-binary hash with an unchanged source hash is a red flag** requiring the rebuild. | (a) `build.py` run twice in a row produces byte-identical binaries and manifest (determinism, design task 2.2). (b) The reviewer checklist in `docs/agents/tester.md` and the `CONTRIBUTING.md` build section both name the rebuild-and-compare step for `tests/fakes/bin/**` **and** the source-unchanged-but-binary-changed red flag. (c) `SOURCE.sha256` records the exact Go version so the reviewer can reproduce it. | Yes (process control) |
| **REQ-3** | To make the binary⇄source tie **automatic** rather than a manual reviewer step, a CI job (where the pinned Go toolchain is available — separate from the offline `pytest` gate, which stays Go-less per the "Tests are offline" non-negotiable) SHOULD reproducibly rebuild all `tests/fakes/bin/**` targets and fail if any rebuilt binary is not byte-identical to the committed one, or if the manifest's per-binary hashes or Go version do not match. This is the only control that catches a **source-preserving** binary swap without relying on a human. | (a) On an unmodified tree the CI job rebuilds and matches every committed binary and the manifest → passes. (b) Replace one committed binary (and edit its manifest hash to match) **without** touching the Go source → the job fails on the byte-compare, where REQ-1 and the source-hash check both pass. (c) The job runs outside `pytest` and is not required for the offline Go-less gate. | No (recommended; raises assurance, requires Go in CI) |

REQ-1 and REQ-2 are already tracked by the `native-fake-bd` change. REQ-3 is **new** work identified by this ticket and is listed in `.orch-result.json`.

## Risk register

| ID | Risk | Likelihood | Impact | Score | Treatment | Measures | Requirement | Status | Residual |
|---|---|---|---|---|---|---|---|---|---|
| **R-1** | A tampered or substituted committed fake-`bd` binary (`tests/fakes/bin/<goos>-<goarch>/bd[.exe]`) is executed directly from the repo by the test fixture (PATH injection), running arbitrary code in the test trust boundary. T/S within that boundary. The sharp sub-case is a **source-preserving** swap: a binary changed without touching the Go source (beads-orch-ca6). | Low (2) — a malicious binary must pass PR review; binaries are produced by a human build step, not by dispatched agents (agents write no production code and do not rebuild the fakes) | High (4) — arbitrary code execution with the developer's rights on every machine that runs the suite, and on the gate host (agent worktree on the dispatcher), bounded only by the container/VM deployment assumption; the fake's "no network / no fs beyond `BEADS_DIR`" is convention, not an enforced sandbox | **8** (medium) | Mitigate | reproducible build (pinned toolchain, `-trimpath`, `CGO_ENABLED=0`); source + per-binary hashes in `SOURCE.sha256`; freshness test extended to check committed-binary hashes and the Go version (**REQ-1**); mandatory reviewer rebuild-and-compare, with the source-unchanged-but-binary-changed red flag, for `tests/fakes/bin/**` changes (**REQ-2**); optional automated CI rebuild-and-compare (**REQ-3**); `.gitattributes … binary` surfaces changes as binary diffs; container/VM deployment bounds blast radius | REQ-1, REQ-2, REQ-3 | **Open** — as of beads-orch-ca6 the binaries + manifest are committed but **not yet executed** by the suite (`conftest` still resolves `bd` to the Python fake), and **no offline automated manifest check exists** (`tests/test_fake_bd.py` not merged, so not even the source-hash check runs); no reviewer-rebuild step is documented. Today the sole control is PR review. | Low–medium. For a **source-preserving** swap, the designed source-hash check is a no-op and REQ-1 is defeated by a same-commit manifest edit; the only catches are manual manifest review + REQ-2's rebuild (a **manual** step a merge can skip) or REQ-3's automated rebuild (requires Go in CI, not yet adopted). The residual (reviewer skips the rebuild; a tampered honest-looking binary ignores the `BEADS_DIR`-only convention) is bounded by the container/VM deployment assumption. Score 8 < 12, treated here (not accepted); revisit — and prefer adopting REQ-3 — if REQ-2 cannot be made a blocking review item. |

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
| A committed fake `bd` binary hides code a reviewer cannot read, or is swapped for a tampered one **without touching the Go source** | reproducible build (pinned Go toolchain in `go.mod`, `-trimpath`); source **and** per-binary hashes in `tests/fakes/bin/SOURCE.sha256`. **Note:** no offline automated manifest check runs today (the freshness test is not merged), and even the designed source-hash check is a no-op for a source-preserving swap; REQ-1's per-binary check is defeated by a same-commit manifest edit. The binary⇄source tie needs the reviewer rebuild (REQ-2) or an automated CI rebuild (REQ-3); manual review of the per-binary manifest hashes is the only line until then. See the STRIDE table and R-1. | medium until REQ-1/REQ-2 land (REQ-3 for automation) — relies on a manual reviewer rebuild; then low |
| The Python and native fakes drift apart | the parity test runs a fixed command sequence against both and compares exit codes, parsed output and parsed `db.json` | low (but parity only covers the fixed sequence, not off-path behaviour — see R-1) |
| Endpoint security quarantines the committed `.exe` | a single stable committed path (better for reputation caches than a per-test temp copy) plus the `ORCH_TEST_FAKE_BD=python` fallback and an IT exclusion | accepted |

The fake `bd` runs as a subprocess only inside the test harness, with the developer's own rights. An **honest** fake has no network access and no filesystem access beyond `BEADS_DIR`, and it never runs when the dispatcher runs against real repos, so it does not change the dispatcher's runtime trust surface. That boundary is a property of the reviewed source, not an enforced sandbox: a *tampered* committed binary could ignore it, which is why R-1 tracks the integrity of the committed artefact rather than the behaviour of the honest one.
