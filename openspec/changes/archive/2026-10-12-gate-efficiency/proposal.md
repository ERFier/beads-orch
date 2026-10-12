# Proposal

## Why

Tests now take most of the time orch spends on a ticket, and much of it repeats work orch already did. In the changes `gate-correctness` (`beads-orch-wej`) and `plan-integrity` (`beads-orch-0xl`), the shell calls in which agents ran `pytest` or `ruff` themselves took 76–77% of 545 agent minutes (docs/run-statistics.md). Full-suite runs alone took 295 minutes:

- implementers: 115 runs, 160 minutes
- reviewers: 97 runs, 114 minutes
- architects: 11 runs, 21 minutes

orch's own attempt gate and merge gate come on top, but they are not logged. The suite has grown to 1034 tests and takes about 5½ minutes. Three things cause the repetition:

- **Every role re-runs the full suite.** `reviewer.md` says "Run the repo's gate yourself", although orch ran the gate on the same commit just before it created the review, and reviewers cannot change code. `AGENTS.md` (must-do 2, "Pass the gate") makes implementers and architects run the full suite, although their prompt asks only for the ticket's `TEST:` line, and the merge gate runs the full suite anyway since 0.4.0.
- **The merge gate always runs, even when nothing changed.** If an approved merge is refused for a reason outside the code (the main checkout is on another branch, or it has uncommitted changes), `orch approve` runs the full suite again on the identical tree. The same happens when the base branch has not moved since a green full gate.
- **One flaky test costs a whole attempt or a rework.** On 2026-10-08, `xgb.2.1` failed orch's gate twice on `test_concurrent_stale_takeover`, which fails in about one run in 15. Its code had not changed, and the ticket escalated to `impl-complex` for nothing. On 2026-10-10, `782.25` was sent back after an approved review because of a timing-dependent flow test that passed on the next run (`beads-orch-gz4`).

There is also no cheap gate for tickets without a `TEST:` line. They run the full `test_command` per attempt and again at merge, and the suite has no marker to leave out the slow end-to-end tests (`beads-orch-74p`).

## What Changes

**Who runs which tests**

- **Reviewers get the gate result instead of re-running it.**
  - orch adds a line "Acceptance gate: `<command>` passed on `<commit>`" to the review prompt (new placeholder `$GATE_RESULT`).
  - The bundled `reviewer.md` and `security-review.md` stop asking for a full gate run. A reviewer runs targeted tests only when it needs evidence for a finding.
  - First lines of all prompts stay unchanged, so the fake agent still recognises its role.
- **Implementers, testers and architects run the ticket's selection, not the full suite.**
  - `worker.md`, `tester.md` and `architect.md` already say to run the `TEST:` line.
  - This repo's `AGENTS.md` must-do 2 and `docs/agents/*.md` change to match: in a dispatcher run, run the ticket's `TEST:` line plus the linters; the full suite is the merge gate's job. A human working interactively still runs the full gate.

**New gate behaviour in orch**

- **New optional per-repo key `attempt_test_command`.** It is the attempt gate for tickets without a `TEST:` line. The order becomes: `TEST:` line, then `attempt_test_command`, then `test_command`. The merge gate keeps running `test_command`. Without the key, nothing changes.
- **orch skips a gate that already passed on the same tree.**
  - After a green gate, orch records the tree id of the checked code (`HEAD^{tree}`) together with a fingerprint of `gate_shell`, `gate_setup` and the command.
  - A later gate with the same fingerprint on the same tree is skipped and logged as such, both in the attempt gate and in the merge gate.
  - Typical cases: a re-approve after a checkout hold, and a merge when the base branch has not moved since a green full gate.
  - A new optional per-repo boolean `reuse_gate_results` (default `true`) turns the skip off for gates that depend on something outside the tree.
- **New optional per-repo key `gate_rerun`.**
  - When a gate fails with a code failure, orch runs `gate_setup` and then `gate_rerun` once, for example `python -m pytest -q --lf` to rerun only the tests that failed.
  - If the rerun passes, the gate counts as passed. orch logs "flaky", emits a new hook event `gate_flaky`, and records the failed run's output tail in one open backlog ticket per repo, "Flaky tests in the `<repo>` gate", deduplicated like `orch backlog`.
  - If the rerun fails, the outcome is today's failed attempt, or today's send-back at merge.
  - Without the key, there is no rerun. Environment failures and setup failures are never rerun.

**This repo**

- **The `e2e` marker.**
  - A pytest marker `e2e` is registered in `pyproject.toml`. It goes on the tests that start `orch` as a subprocess against a temp workspace and run several loop passes: the flow tests, and the lock tests that start several processes.
  - `docs/development.md` documents it.
  - This workspace's `orch.toml` gets `attempt_test_command = 'ruff check . && ruff format --check . && python -m pytest -q -m "not e2e"'` and `gate_rerun = 'ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none'`. This is a manual step for the user after release.
- **ADR-0013** covers the gate stages: which command runs where, the tree record and why skipping is safe, and the rerun rule. `docs/architecture.md`, `docs/extending.md`, the template `orch.toml` and changelog fragments are updated.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `acceptance-gate`:
  - the attempt-gate order with `attempt_test_command`
  - skipping a gate already passed on the same tree
  - the single rerun of a failed gate through `gate_rerun`
  - the gate result handed to reviewers
- `test-harness`: an `e2e` marker selects the end-to-end tests, so `-m "not e2e"` runs the rest.

## Impact

- **Code:**
  - `gitops.test_cmd`, `gitops.run_gate` and `gitops.do_merge`
  - `kinds.process_work` (record the gate result) and `kinds.process_review` (`$GATE_RESULT`)
  - `config.py` (three new optional per-repo keys, validated at load)
  - `hooks` event list (`gate_flaky`)
  - a small helper that files or updates the flaky-tests backlog ticket, reusing the deduplication of `orch backlog`
- **State:** a new optional per-ticket field holding the last green gate (tree id, fingerprint, commit). Old state files load unchanged.
- **Prompts:** `reviewer.md` and `security-review.md` (`$GATE_RESULT`, no full gate run). The fake agent needs no change, because first lines are kept.
- **Config contract:** three new optional keys and one new hook event. Nothing breaks, but there is one behaviour change: the skip is on by default. It is logged every time, and `reuse_gate_results = false` restores today's behaviour (`changed` fragment).
- **Docs:** ADR-0013, `docs/architecture.md`, `docs/extending.md`, `docs/development.md`, `AGENTS.md`, `docs/agents/implementer.md`, `docs/agents/reviewer.md` and the template `orch.toml`.
- **Out of scope:**
  - running tests in parallel (pytest-xdist)
  - narrowing `TEST:` lines further
  - flow-first scheduling (`beads-orch-xrd`)
  - a run journal with gate durations (`beads-orch-igz`)
