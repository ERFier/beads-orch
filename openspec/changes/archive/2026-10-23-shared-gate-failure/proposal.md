# Proposal

## Why

- **One breakage gave four tickets the same fix ticket.** This was observed on 2026-10-21 in the change `short-commands`.
  - `beads-orch-wcsz.18` changed the output of `orch unpause`, and three e2e tests became stale.
  - That made the merge gates of `beads-orch-wcsz.22`, `wcsz.23`, `wcsz.24` and `wcsz.38` fail.
  - Each of the four was sent back and later escalated to replan. The replans of `wcsz.22`, `wcsz.23` and `wcsz.24` each created the same fix ticket: `wcsz.22.1`, `wcsz.23.1` and `wcsz.24.1`. Only the replan of `wcsz.38` noticed `wcsz.22.1` and made its ticket depend on it.
  - Meanwhile orch kept dispatching the failing tickets instead of the fix. That cost about six failed full merge gates, about 1 h in total.
- **Cause, replan side.** The replan prompt (`replanner.md` plus `ticket_context`) shows only the ticket itself, its findings and its last two history entries. The replanner is not shown the other open tickets of the change. It also has no way to say "wait for that existing ticket" that orch checks: the prompt must not contain `bd dep add $TICKET` (escalation, "A ticket with open sub-tickets waits for them").
- **Cause, merge side.** A failed merge gate of a change member always goes through `route_merge_failure`. That means `reopen_after_merge_failure` and a send-back to `impl-complex`, even when another open ticket of the same change already targets the failing tests.
- **Duplicates ran as empty diffs.** `wcsz.23.1` and `wcsz.24.1` started after `wcsz.22.1` had merged. Their branches added nothing over `feature/short-commands`. Yet each still went through the whole path:
  - an agent run and the attempt gate;
  - a review of an empty diff;
  - a full merge gate (496 s and 664 s);
  - a no-op merge.
  
  `process_work` has no check for a branch that equals its target. The existing no-change rule (escalation, "A run that changes nothing after a send-back is a failed attempt") covers only an unchanged tree after a send-back.
- **Repeated questions kept a ticket with the human.** This was observed on 2026-10-22.
  - `beads-orch-5qhn.4` asked four `answer:human` questions about the same function. Each was about the latest symptom of one conflict between the ticket's constraints.
  - An option that questioned the constraint appeared only in the third question.
  - The ticket was blocked from 22:44 to 09:50, and its agent ran four times.
  - orch has no limit on questions per ticket. The prompts' ask sections do not tell the agent what to do when an earlier answer did not resolve the point.
- **The savings are a hypothesis.** The minutes above are what the observed runs cost, not a measured saving of this change. Task 6.2 counts what the new paths avoided after release, from `orch logs` and the journal: merge gates, reviews and question round trips.

Candidates: beads-orch-04k2, beads-orch-0onm, beads-orch-dobu

This change takes these candidates:
- `beads-orch-04k2`: replans and dispatch reuse an existing fix ticket for a shared merge-gate failure;
- `beads-orch-0onm`: skip the review and the merge gate for a ticket whose branch adds nothing over its target;
- `beads-orch-dobu`: escalate repeated questions on one ticket to replan instead of asking the human again.

Out of scope:
- Routing a merge-gate failure outside the ticket's diff to the change as a whole, for example by rerunning the gate on the integration branch. That was an optional idea in `beads-orch-04k2`.
- Running a gate on the target branch to prove that a failure is shared.
- Changing the dispatch order (stages of `dispatch-order`). A held ticket waits through a dependency, not through a new stage.
- Changing the escalation chain, `max_attempts`, `max_replans` or `max_sendbacks`.

## What Changes

- **A branch that adds nothing closes without review and merge.** Take a work ticket whose run passed the attempt gate. If the tree of its branch equals the tree of its target branch after the base sync, orch closes it with the reason `no change: already on <target>` and the agent's summary. It creates no review ticket, runs no merge gate and makes no merge. It removes the ticket's worktree and branch, logs one line and emits the new hook event `closed_unchanged`. The existing "no change after send-back" rule is checked first and stays as it is.
- **A merge-gate failure that another ticket of the change targets holds the ticket.** This applies to a change member that fails its merge gate into the integration branch, when all of these hold:
  - the failing tests named by the gate lie in files that the ticket's diff does not touch;
  - another open ticket of the same change names each of those files in its `TEST:` line or its `Files:` section.
  
  orch then adds a dependency from the failed ticket to that ticket and keeps `ready-to-merge`. It counts no send-back and starts no agent run. The merge pass skips a ready-to-merge ticket with an open blocker. Once the blocker is closed, the merge is retried with a fresh merge gate. Otherwise the failure is routed as today.
- **A replan sees the other open tickets of its change and can wait for one.** The replan context gets a section "Open tickets of this change". It lists the id, title, `TEST:` line and `Files:` paths of each, at most 20. The replanner prompt tells the agent to name an existing ticket that already covers the cause in the new result field `depends_on`, instead of creating a duplicate. orch checks every id and adds the dependency only for one that passes:
  - it is an open ticket of the same change;
  - it is not the ticket itself, an ancestor or a descendant;
  - the dependency closes no cycle.
  
  orch logs every id it rejects.
- **The third question on a ticket goes to a replan.** Take a work ticket's run that ends with an open `answer:human` question. If that is at least the third question on the ticket since its last replan, and a replan role is reachable through `escalate_to` with the replan budget left, then orch answers the question itself as `routed to replan`. It moves the ticket to the replan role and does not notify the human. The replan sees all questions and answers through the existing "Answered questions" section. Otherwise the question goes to the human as today, and the notification `orch ask` deferred is sent then.
- **The ask sections of the bundled prompts get one rule.** If an answered question on the same point exists, the agent names the ticket or spec constraint that blocks it and offers an option that relaxes or drops it.

New, all additive and optional:
- the result field `depends_on` (list of ticket ids, replan results only; ignored elsewhere and by older versions);
- the ticket state field `questions_at_replan` (int; absent means 0);
- the hook event `closed_unchanged`.

No new `orch.toml` key. The question threshold is fixed at 3 (design Decision 6). No new command, kind or module. Not BREAKING for `orch.toml`, `state.json` or result files. Changelog fragments: one `added` fragment and one `changed` fragment.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `escalation`: a work ticket whose branch adds nothing over its target closes without review or merge gate. A replan result may name existing tickets of the change to wait for. The third question on a ticket since its last replan routes the ticket to a replan while the replan budget lasts.
- `change-integration`: a merge-gate failure of a change member whose failing tests another open ticket of the change targets holds the member behind that ticket instead of sending it back. The merge pass skips a ready-to-merge ticket with an open blocker.
- `agent-prompt-rules`: the ask sections of the bundled prompts tell the agent to name the blocking constraint, and to offer an option that relaxes it, when an earlier answer on the same point exists. The replanner prompt asks to reuse an existing ticket of the change through `depends_on`.

## Impact

- **Code:**
  - `src/beads_orch/kinds.py`: the empty-branch close in `process_work`, question routing after a work run, and `depends_on` handling in `_process_meta`;
  - `src/beads_orch/gitops.py`: the shared-failure hold in `route_merge_failure`;
  - `src/beads_orch/loop.py`: the blocker check in `_merge_pending_ready`;
  - `src/beads_orch/agents.py`: the "Open tickets of this change" section of the replan context;
  - `src/beads_orch/cli.py`: the deferred notification in `cmd_ask`;
  - `src/beads_orch/agentcli.py`: `depends_on` accepted by `orch-agent result`;
  - `src/beads_orch/hooks.py`: the event `closed_unchanged`.
- **Prompts:** `replanner.md` (the reuse rule and `depends_on`), and the ask sections of `worker.md`, `tester.md`, `planner.md`, `system-planner.md`, `proposer.md`, `architect.md`, `security-architect.md`, `system-architect.md`, `system-security-architect.md` and `replanner.md`. First lines and spec-input headings are unchanged.
- **Docs:** a new ADR-0033 and a line in `docs/decisions.md`. Also:
  - `docs/architecture.md`: the result fields, the state table and the escalation section;
  - `docs/extending.md`: the hook events;
  - `docs/agents/`: the ask rule;
  - `docs/security/threat-model.md`: the new requirements REQ-192 to REQ-195.
- **Tests:** unit tests for the matching, the validation of `depends_on` and the question count; integration tests with the fake `bd`, the fake agent and temporary git repos for the four behaviours. There is no new e2e test.
- **Invariants:**
  - The closing path never merges. It deletes only the ticket's own branch, through the existing `remove_worktree`.
  - The hold adds a Beads dependency and moves no branch. Branches move only through `merge_into`, as before.
  - The new hook event goes through `hooks.emit` and cannot stop the loop.
  - Failing test ids and ticket text are only compared as strings and are never an argument or a command (REQ-6).
