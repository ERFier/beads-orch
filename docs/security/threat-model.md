# Threat model (initial)

Status: Draft · to be completed by the security architect as DFD, STRIDE table, requirements and risk register.

## Trust boundaries

| Zone | Contents | Trust |
|---|---|---|
| Operator | `orch.toml`, plugins, the installed package, `bd`, git | trusted |
| Reviewed repo content | bundled prompts, role notes, ADRs, AGENTS.md (merged after review) | trusted as far as review goes |
| Agent output | result files, ticket text written by agents, `bd remember` entries, answers by agents | **untrusted** |
| Agent input | everything agents read: code, issues, untrusted project data | **untrusted** |

The committed test fakes under `tests/fakes/bin/**` are executables that live in the **Reviewed repo content** zone, so they are trusted only as far as review goes. A reviewer cannot read an opaque binary the way they read source, so review is meaningful only together with the two controls that make the binary reproducible from readable source: the reproducible build (pinned Go toolchain, `-trimpath`) and the source-hash manifest in `tests/fakes/bin/SOURCE.sha256`, which a reviewer rebuilds and compares against.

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
| A committed fake `bd` binary hides code a reviewer cannot read | reproducible build with the Go toolchain pinned in `go.mod` and `-trimpath`; per-binary and source hashes in `tests/fakes/bin/SOURCE.sha256`; a freshness test that fails on source/binary drift and names the rebuild command | low — a reviewer can rebuild and compare hashes |
| The Python and native fakes drift apart | the parity test runs a fixed command sequence against both and compares exit codes, parsed output and parsed `db.json` | low |
| Endpoint security quarantines the committed `.exe` | a single stable committed path (better for reputation caches than a per-test temp copy) plus the `ORCH_TEST_FAKE_BD=python` fallback and an IT exclusion | accepted |

The fake `bd` runs as a subprocess only inside the test harness, with the developer's own rights. It has no network access and no filesystem access beyond `BEADS_DIR`, and it never runs when the dispatcher runs against real repos. It therefore does not change the dispatcher's runtime trust surface.
