# Proposal

## Why

- **`orch approve` ran a merge gate in the user's terminal.** On 2026-10-20, after the first change-pipeline test, the user ran `orch approve beads-orch-c3xj` in a second terminal while `orch run` was running in the first. The command did not just record the approval: it ran `gitops.do_merge` in the calling process (base sync, the full merge gate of about 7 minutes, `merge_into`, a possible send-back). The user expected it to set the approval and let `orch run` do the work.
- **User rule (2026-10-20, `beads-orch-ubxf`):** the only long-running command is `orch run`. Every other command changes, checks or prints state and exits. `orch doctor` is the one approved exception: it may run as long as its checks need (`--gate`, `--live`), but it writes nothing (no Beads, git or state changes).
- **Today `cmd_approve` is the only command that breaks the rule.** It is also the only path that runs a merge gate outside the loop, so two gates can run at once in one workspace, and a merge started by `orch approve` races with the loop's own merge pass. The rule prepares `orch-remote` (`beads-orch-4bz`, commands from another machine against a running orch) and parallel dispatch (`beads-orch-dxl`, one scheduler decides what runs, including gates).
- **A pause can only be ended by hand, not started.** `orch unpause [provider]` exists (ADR-0015 Decision 4), but a provider pause is set only by orch itself on a usage limit or a network failure (`kinds.handle_unavailable`). On 2026-10-19 the user asked for `orch pause` as its counterpart (`beads-orch-kgmg`), and for a way to hold all new agent runs before maintenance, a reinstall or a machine standby without stopping `orch run`.

Candidates: beads-orch-ubxf, beads-orch-kgmg

This change takes the candidates `beads-orch-ubxf` (short-commands) and `beads-orch-kgmg` (manual-pause). Both are short state-changing commands that `orch run` acts on at its next pass.

Out of scope:
- `orch-remote` (`beads-orch-4bz`) and parallel dispatch (`beads-orch-dxl`); this change only makes them possible.
- Waking a sleeping `orch run` early from another process. A recorded approval or pause takes effect at the loop's next pass (`[general] poll_s`).
- Withdrawing an approval (`orch unapprove`). An approval ends with the merge, a send-back, a hold or a moved branch.
- Changing `orch doctor`. It stays the documented exception.

## What Changes

- **`orch approve <id>…` records the approval and exits.** It checks each id as today (`ready-to-merge`, known repo), stores who approved, when, and the branch tip it approved in the new state section `approvals`, removes `needs-human` from a ticket whose merge was held, prints `<id>: approved; orch run merges it at its next pass.` and exits. It runs no gate, no merge and no `git merge`.
- **`orch run` merges approved tickets.** Its merge pass merges every `ready-to-merge` ticket or change epic with a valid approval, whatever the repo's `require_approval` mode or a pipeline hold, with the existing `do_merge` bound to the approved tip. A merge that waits keeps the approval and is retried at the next pass; a merged, held or sent-back ticket loses it. A branch that moved after the approval voids it, and the ticket waits for a new `orch approve`.
- **Only `orch run` and `orch doctor` run long.** A guard test fails when any other subcommand can reach a merge, a gate or an agent run. `orch doctor` writes no Beads, git or state change.
- **`orch pause <provider> [--for DURATION | --until TIME] [--reason TEXT]`** sets a manual pause (class `manual`) that the loop treats like any provider pause. Without `--for` or `--until` it lasts until `orch unpause`. An automatic pause never replaces or clears a manual one.
- **`orch pause --all [--for … | --until …] [--reason TEXT]`** holds the dispatch of every new ticket and every new agent run (the approval summary included). The merge pass with its merge gates, the gate-debt check and the pipeline's steps that run no agent continue.
- **Visibility.** `orch status` and `orch pending` show approvals waiting for the loop; `orch status` shows manual pauses and the dispatch pause with who set them, until when and the reason. `orch unpause` also ends manual pauses and the dispatch pause and prints what it ended.
- **Completion** offers the configured providers for `orch pause`.

New CLI command: `orch pause`. Changed CLI command: `orch approve` (records instead of merging).

New state fields:
- section `approvals`: `{"<db>:<id>": {"by", "at", "tip"}}`, written by `orch approve`, removed by `orch run`;
- top-level `dispatch_pause`: `{"by", "since", "until", "reason"}` (`until` may be `null`), written by `orch pause --all`, removed by `orch unpause` or on expiry;
- in a `paused` entry of class `manual`: the fields `by` and `since`, and `until` may be `null`.

No new `orch.toml` key, result field, hook event or module. Not BREAKING for `orch.toml` or result files. **Changed behaviour:** a script that relied on `orch approve` merging before it exits must now wait for `orch run`; the change needs a `changed` fragment.

## Capabilities

### New Capabilities

- `short-commands`: only `orch run` runs long; every other command changes, checks or prints state and exits; `orch doctor` is the exception that writes nothing.
- `manual-pause`: `orch pause` for one provider and for all dispatching, its state, and how `orch unpause` and `orch status` show and end it.

### Modified Capabilities

- `merge-approval`: `orch approve` records an approval bound to a tip, and the loop merges approved tickets.
- `change-integration`: the change merge after `orch approve <epic>` is done by `orch run`.
- `environment-failures`: a held merge is retried by a new `orch approve`, merged by the loop.
- `dispatcher-lifecycle`: concurrent `orch approve` and `orch pause` keep their state changes.
- `agent-failure-handling`: `orch unpause` ends manual pauses and the dispatch pause.
- `cli-help`: completion for `orch pause`.
- `status-report`: approvals waiting for the loop, manual pauses and the dispatch pause.

## Impact

- **Code:**
  - `cli.py`: `cmd_approve` records only; new `cmd_pause`; `cmd_unpause`, `cmd_status`, `cmd_pending` and the completion extended.
  - `loop.py`: `_merge_pending_ready` merges approved units and consumes approvals; `next_ticket` and `_summarize_waiting` respect the dispatch pause.
  - `state.py`: the `approvals` section in `_DICT_SECTIONS`, manual entries in `pause_entries`, a `dispatch_pause` reader.
  - `kinds.py`: `handle_unavailable` leaves manual entries alone.
- **Tests:** a unit guard test over the call graph of the subcommand handlers; unit and integration tests per behaviour; the e2e flows that call `orch approve` wait for the next loop pass instead of the command.
- **Docs:** README (approve and pause), `docs/architecture.md`, `docs/extending.md` where it names `orch approve`, `docs/security/threat-model.md` (the `approvals` entry as a trusted store), ADR-0030, changelog fragments.
- **Security:** the approval is bound to the approved tip, so a later agent commit voids it. The `approvals` section and the pause entries are as trusted as the rest of `state.json` (a same-user write is the accepted R-35 class); malformed entries count as absent. The reason text is shown only after control characters are removed and is cut to 200 characters.
- **Invariants:** branches still move only through `merge_into`, now only inside `orch run`; no push, no tag; no new hook event. The approval rules of `orch.toml` are unchanged: a merge into the base branch with `require_approval = true` still needs a human `orch approve`.
