# Proposal

## Why

- **User request 2026-11-08 (`beads-orch-1agv2`).** Cheap models often fail the attempt gate on formatting and lint that a formatter or autofix would have fixed. Frontier models do too, less often.
- **Measured 2026-11-08 from the ticket histories in `state.json`** (failed attempts by cause, as reported in the candidate):
  - `impl-simple`: 56 failed attempts. 24 were formatting only, 8 lint, 2 formatting plus another failure, 7 tests, 15 other or no change. About 60 % had a cause an autofix can remove.
  - `impl-complex`: 50 failed attempts. 0 formatting only, 1 lint, 2 formatting plus another failure.
  - Attempt-gate failure rate: `codex-luna` 41 of 144, `claude-haiku` 12 of 159, `claude-sonnet` (`impl-complex`) 66 of 1041.
- **Each such failure costs one more agent run.** After the attempt limit the ticket escalates to `impl-complex`. That works against keeping cheap work on `impl-simple` (change `more-impl-simple`, candidate `beads-orch-6t7zx`).
- **No fixer runs today (develop `e2144751`).** `kinds.process_work` commits the agent's worktree with `gitops.commit_all` right after the post-run checks. The attempt gate then runs `attempt_check_command` (this repo: `ruff check . && ruff format --check .`), which only reports.
- **A saving is not claimed.** Fewer failed attempts, fewer escalations and a higher `impl-simple` share are a hypothesis. The Workflow follow-up measures them.

Candidates: beads-orch-1agv2

Coverage: beads-orch-1agv2 full

## What Changes

- **A per-repo fix command (new REQ-684).** A new optional key `[repos.<db>] fix_command` (string, default `""`). When it is set, orch runs it in the ticket's worktree after every work-ticket agent run whose result orch commits (`done`, and the tester's `defect`), before `commit_all`. It runs through the gate shell after `gate_setup`, like a gate command. The files it changes become part of the agent's commit. Unset or `""` keeps today's behaviour exactly.
- **The fix command never fails a run (new REQ-685).** A non-zero exit, a timeout or a failing `gate_setup` is logged (`<ticket>: fix command failed (…)`) and noted in the ticket history. The run goes on to the commit and the attempt gate, which still decides.
- **Validated, probed and shown (new REQ-686).** A non-string value is rejected at load, naming the repo and the key. `orch doctor --gate` probes its first program like the other gate commands. `orch config show` lists the key from the catalog. The built-in feature `fix-command` (opt-in, `docs/guide/how/fix-command.md`) registers the key.
- **Merge resolution and replans are covered** without a separate path. A conflict resolution ticket (ADR-0038) and the run after a replan are work tickets and go through `kinds.process_work`. The replanner itself (`_process_meta`) commits no worktree, so there is nothing to fix there.
- **ADR-0160** records the decisions and the rejected alternatives (a git pre-commit hook, a fix step inside the gate, letting a failing fixer fail the run).
- **Docs.** The new guide page `docs/guide/how/fix-command.md`, a sentence in `docs/guide/how/gate.md`, `docs/extending.md`, `docs/architecture.md` (the run sequence and the security model), the configuration templates, the security index and an `added` fragment.

New:
- `orch.toml`: `[repos.<db>] fix_command` (string, optional, default `""`);
- feature: `fix-command`;
- log line: `<ticket>: fix command failed (<exit N | timed out | gate_setup failed>)`, and the same text in the ticket history.

No new CLI command or option, state field, result-file field, hook event, notification event, Beads label, journal line type, flow node or edge, or dependency.

Out of scope:
- **Setting `fix_command` in this repo's `orch.toml`.** The installed orch does not know the key before the release. It is a Workflow follow-up.
- **Running the fixer in the merge gate, the release gate or after a reviewer run.** A reviewer does not commit, and the merge gate tests the merge result.
- **Agent- or ticket-chosen fix commands.** Only `orch.toml` sets the command; no ticket text or result field is read.
- **A separate timeout key.** The fix command uses `[general] timeout_s`, as `run_command` does.
- **Running the fixer after a `failed` result.** orch commits nothing then.

## Capabilities

### New Capabilities

- `fix-command`: ADDED "A repo's fix command runs before the agent's commit" (REQ-684), "A failing fix command never fails the run" (REQ-685) and "fix_command is validated, probed and registered" (REQ-686).

### Modified Capabilities

None.

## Impact

- **Code:**
  - `confkeys.py`: the key `repos.*.fix_command`;
  - `config.py`: the string check in `_check_gate_keys`;
  - `gitops.py`: `run_fix(db, path, ticket)` on top of `_gate_once`, and the feature `fix-command`;
  - `kinds.py`: the call in `process_work` before both `commit_all` calls of an accepted result;
  - `doctor.py`: `fix_command` in `_GATE_FIELDS`;
  - `templates/orch.toml`, `templates/orch-workspace.toml`: the commented key.
- **Tests:**
  - unit: the config check, the catalog default and template line, the feature registration;
  - integration: the fixer with the fake agent, the fake `bd` and temporary git repos (its changes in the commit, a failing fixer, unset key, the defect path, a resolution ticket), and the doctor probe.
- **Invariants:** no push, tag, branch move or merge is added. Hooks are untouched. The command comes only from `orch.toml` and runs through the gate shell, like `test_command` and the pipeline commands of ADR-0026 Decision 5. It runs in the ticket's worktree, where the attempt gate already runs code the agent wrote, so it adds no new trust boundary.
