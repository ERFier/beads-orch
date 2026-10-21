# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0030-short-commands-and-manual-pause.md` with design Decisions 1–6, their rejected alternatives and the invariants paragraph. Add its line to `docs/decisions.md`.
  - Verify: the ADR follows the format of ADR-0029, says the change is not BREAKING for `orch.toml` or result files, and names the behaviour change of `orch approve`.
  - Verify: it names every new item: the command `orch pause` (with `--all`, `--for`, `--until`, `--reason`), the state section `approvals`, the top-level state field `dispatch_pause`, the pause class `manual` with `by`, `since` and `until = null`, and the merge kind `approval-moved`.

## 2. Short-command guard

- [ ] 2.1 Add the guard test (Decision 1): build the static call graph of `beads_orch` from the AST and fail, naming the handler and the path, when a subcommand handler other than `cmd_run` and `cmd_doctor` reaches `gitops.do_merge`, `gitops.run_gate`, `agents.run_agent` or `loop.run`. Take the handlers from the parser, so a new subcommand is covered without editing the test.
  - Depends on 3.1 (today's `cmd_approve` reaches `do_merge`, so the guard lands after it).
  - Verify with one test in `tests/unit`: it passes on the real handlers, and a parametrized case with a synthetic module proves it reports an indirect path.
- [ ] 2.2 Check that `orch doctor --gate` writes nothing (the `orch doctor` exception).
  - Verify by extending the existing doctor gate test in `tests/integration`: the state file, all branch refs and the fake `bd` call log show no write after the run. No new test file.

## 3. Approval

- [ ] 3.1 Change `cmd_approve` to record approvals (Decision 2): `approvals` added to `state._DICT_SECTIONS`, the tip read with `git rev-parse` of the integration branch for an epic and the ticket branch otherwise, `needs-human` removed for a held merge, the new output lines, no `preflight.shell_check`, no `do_merge`.
  - Verify with one parametrized test in `tests/integration` (temporary git repo, fake `bd`): a ready ticket (entry with user, time, tip; nothing merged; no gate run), a not-ready ticket, a missing branch, a repeated approval with the same tip, a held merge (`needs-human` removed).
- [ ] 3.2 Merge approved units in `loop._merge_pending_ready` (Decision 3) with `do_merge(..., decided=<tip>)`; add the kind `approval-moved` for an approved branch that moved, in `MERGE_WAIT_KINDS`; consume, keep or void the approval per outcome; remove malformed entries and entries of tickets that are closed or no longer `ready-to-merge`.
  - Verify with one parametrized test in `tests/integration`: merged under `require_approval = true` (entry removed, log names the approver); a moved target (entry kept); an agent commit after the approval (not merged, entry removed, one notification); a gate failure (sent back, entry removed); a malformed entry (removed, nothing merged); an approved proposal under a pipeline hold (merged).
  - Verify: the automatic `"policy"` merges keep REQ-130; the existing policy tests pass unchanged except for the kind name where they assert `moved` for a moved approved branch.
- [ ] 3.3 Move the e2e flows that call `orch approve` to the new behaviour: the command, then one loop pass.
  - Verify: the existing e2e tests for approval, the change merge and the pipeline's `approve-proposal` step pass with one `orch run --once` after `orch approve`; no new e2e test.

## 4. Pauses

- [ ] 4.1 Add `orch pause <provider>` (Decision 4): parsing of `--for` and `--until`, provider check, the `manual` entry, the cleaned reason, refusal inside an agent run; `state.pause_entries` keeps a `manual` entry with `until = null` active; `kinds.handle_unavailable` leaves an active `manual` entry unchanged.
  - Verify with one parametrized test in `tests/unit` on the parsing (`90m`, `2h`, `1d`, `HH:MM` today and tomorrow, ISO local time, past, beyond the horizon, `0h`, both options) and one on `pause_entries` (manual open-ended active, non-manual without `until` still expired).
  - Verify with one test in `tests/integration` for the command: unknown provider (exit 1, state unchanged), a reason with control characters, the refusal inside an agent run; and one for `handle_unavailable`: a quota result during a manual pause keeps the entry, a readable result does not remove it.
- [ ] 4.2 Add `orch pause --all` (Decision 5): the `dispatch_pause` field, `next_ticket` and `_summarize_waiting` holding while it is active, the `dispatch paused` and `dispatch resumed` log lines, malformed values counted as absent; a bare `orch pause` exits 2.
  - Verify with one test in `tests/integration`: with a ready ticket and an approved `ready-to-merge` ticket, one `orch run --once` merges the approved one and starts nothing; after `orch unpause` the next pass starts the ready ticket.
- [ ] 4.3 Extend `cmd_unpause` (Decision 6): end manual entries and the dispatch hold, print class and setter.
  - Verify by extending the existing unpause test in `tests/integration` with a manual entry and the dispatch hold; no new test file.

## 5. Status, pending and completion

- [ ] 5.1 Show approvals in `orch status` and `orch pending`, manual pauses with setter, end and reason, and the dispatch hold in `orch status` (Decision 6).
  - Verify by extending the existing status and pending output tests in `tests/integration` with an approval, a manual pause and a dispatch hold.
- [ ] 5.2 Add the help texts of `orch pause` and its options, change the help of `orch approve` to `record approvals; orch run merges the approved tickets`, and complete configured providers for `orch pause`.
  - Verify: the existing help test passes with the new options, and the existing completion test gains a case for `pause`.

## 6. Docs

- [ ] 6.1 Update the README (approve and pause), `docs/architecture.md` (the loop merges approved units; the dispatch hold; the short-command rule with the `orch doctor` exception), `docs/extending.md` where it names `orch approve`, `docs/security/threat-model.md` (the `approvals` entry as a trusted store bound to a tip, the R-35 class, the reason text) and the bundled `orch init` templates' comments that say `orch approve` merges. Write the fragments `changelog.d/+approve-records.changed.md` and `changelog.d/+manual-pause.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments, both templates still load, and the bundled-content guard test passes.

## 7. Integration

- [ ] 7.1 Run the merge gate command and `openspec validate short-commands --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-ubxf` and `beads-orch-kgmg`.
- No `orch.toml` change for this repo.
- After the release and restart of `orch run`:
  - Approve the next waiting ticket from a second terminal and check that the command returns at once and the loop merges it at its next pass.
  - Before the next reinstall, use `orch pause --all` instead of stopping `orch run` mid-ticket, and `orch unpause` afterwards.
  - Tell the supervisor script that a merge after `orch approve` now shows up in the loop's console, not in the terminal of the command.
