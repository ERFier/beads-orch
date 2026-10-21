# Design

## Context

- `cli.cmd_approve` runs `preflight.shell_check`, then for each id `gitops.do_merge` (base sync, full merge gate, `merge_into`) and `gitops.route_merge_failure` in the calling process, and saves the state. It skips an id without `ready-to-merge` and ignores `needs-human`; after a held merge (`hold_after_env_fault`, label `needs-human` kept next to `ready-to-merge`) the human runs `orch approve` again to retry.
- `loop._merge_pending_ready` runs once per loop pass. It merges `ready-to-merge` tickets the approval mode allows: members of an integration change always, base-branch merges under `require_approval = false`, and under `"policy"` those whose decision is not human, with `decided=<tip>` so that only that tip (or orch's own base merge on it) is merged (REQ-130). It skips tickets with `needs-human`, held changes, pipeline holds (`approval.forced`, `human_approval`) and base-branch merges under `true`.
- `state.save_state` merges per entry for the dict sections in `_DICT_SECTIONS` and per key for top-level fields, so a command and the loop that write different entries never lose each other's change. Two writers of the same `tickets` entry do: the later save wins for the whole entry.
- Provider pauses live in `s["paused"][provider]` with `until`, `cls`, `detail`, `step`, `notified` and `expired` (ADR-0015 Decision 4). `state.pause_entries` treats an entry without a valid `until`, or with `until` beyond `PAUSE_HORIZON` (8 days 1 hour), as expired. `kinds.handle_unavailable` overwrites an entry on quota or network and removes it after a run with a readable result. `loop._expire_pauses` marks ended entries and emits `provider_resumed`. `cmd_unpause` deletes entries.
- Dispatcher commands are refused inside an agent run (ADR-0007 Decision 4, `AGENT_RUN_REFUSAL`).

## Goals / Non-Goals

**Goals:**
- Every command except `orch run` and `orch doctor` returns after reading or changing state; no command but `orch run` merges or gates.
- `orch approve` keeps its meaning for the approval rules: a merge into the base branch under `require_approval = true` still needs it.
- A human can pause one provider, or all new dispatching, without stopping `orch run`, and end it with `orch unpause`.

**Non-Goals:**
- Waking a sleeping loop from another process.
- Withdrawing an approval by command.
- Changing what `orch doctor` checks.

## Decisions

### 1. Only `orch run` runs long; `orch doctor` is the exception

A subcommand handler other than `cmd_run` and `cmd_doctor` SHALL NOT reach `gitops.do_merge`, `gitops.run_gate`, `agents.run_agent` or `loop.run`. A unit test builds the static call graph of `beads_orch` from the AST (module functions and `module.function` calls) and fails naming the handler and the path when one does. `orch doctor` may run as long as its checks need (`--gate`, `--live`) and writes no Beads, git or state change.

*Alternative:* a runtime guard (an environment flag that makes `do_merge` refuse outside the loop). Rejected: it finds a violation only on the code path a test happens to run, and it adds a check to the merge itself.

*Alternative:* a time limit per command in the tests. Rejected: tests never assert wall-clock time (ADR-0020).

### 2. `orch approve` records an approval bound to a tip

For each id `orch approve` checks, as today, that the ticket exists in a known repo and carries `ready-to-merge` (else prints `<id>: not ready to merge, skipped.`). It then reads the tip of the branch that would be merged: the integration branch for a change epic, else the ticket's branch. It stores `s["approvals"]["<db>:<id>"] = {"by": <local user name>, "at": <UTC ISO time>, "tip": <40- or 64-hex object id>}`. When the ticket also has `needs-human`, it removes that label, because `ready-to-merge` with `needs-human` is a held merge that the human releases by approving again. It prints `<id>: approved; orch run merges it at its next pass.` and exits 0. An id whose branch tip cannot be read is skipped with a message, nothing stored. An existing approval with the same tip is kept and reported as `already approved by <by> at <at>`; one with another tip is replaced. The command no longer runs `preflight.shell_check`.

`approvals` is a new dict section (added to `_DICT_SECTIONS`) written only by `orch approve` and removed only by `orch run`, so the per-entry merge of `save_state` keeps both writers' changes. The local user name comes from `getpass.getuser()`, `"unknown"` when it fails.

*Alternative:* a Beads label `approved`. Rejected: every agent with `bd` access can set a label on its own ticket, so the label would let an agent approve its own merge; the state file is outside every worktree.

*Alternative:* a field in the `tickets` entry. Rejected: the loop writes that entry in the same pass, and `save_state` keeps only one writer's version of an entry.

### 3. The loop merges approved units and consumes the approval

At the start of `_merge_pending_ready`, for each repo, every open `ready-to-merge` ticket or change epic with a valid `approvals` entry is merged with `do_merge(db, tid, s, target, decided=<entry tip>)`, regardless of `require_approval`, the policy decision, a pipeline hold or a stale `needs-human`. The existing skips for held changes stay. Afterwards:
- merged: the entry is removed and the loop logs `<id>: merged into <db>/<target> (approved by <by>). Push when you are ready.`;
- `route_merge_failure` returns `"waiting"` (a moved target, a held change): the entry stays and the merge is retried at the next pass;
- the approved branch moved after the approval (its head is neither the tip nor orch's own base merge on it; `do_merge` reports this apart from a moved target, with the kind `approval-moved` in `MERGE_WAIT_KINDS`): the entry is removed, the loop logs `<id>: approval void, the branch moved after the approval; run orch approve again.` and notifies once;
- `"held"` or `"sent back"`: the entry is removed; a new `orch approve` is needed after the fix or the rework.

A valid entry has exactly the three string fields with an object id as `tip`; anything else counts as absent and is removed by the loop with a log line. An entry of a ticket that is closed or no longer `ready-to-merge` is removed.

*Alternative:* merge approved units after the other merges. Rejected: the human explicitly asked for these; the order inside one pass does not change any result.

*Alternative:* keep merging without a tip check. Rejected: an agent commit after the approval would be merged under the human's approval (the same reason as REQ-130 for automatic merges).

### 4. Manual provider pause

`orch pause <provider> [--for DURATION | --until TIME] [--reason TEXT]`:
- `<provider>` must be the `provider` of a configured tool, else exit 1 naming the known providers.
- `--for` takes `<n>m`, `<n>h` or `<n>d` with a positive integer; `--until` takes `HH:MM` (local time, today or tomorrow if passed) or `YYYY-MM-DDTHH:MM` (local time). An end in the past or beyond `PAUSE_HORIZON` exits 1. Both together are an argparse error.
- It writes `s["paused"][provider] = {"cls": "manual", "until": <UTC ISO or null>, "detail": <reason>, "by", "since", "step": 0, "notified": true, "expired": false}` and prints `paused <provider> until <HH:MM or "orch unpause">`. The reason has control characters removed and is cut to 200 characters.
- `state.pause_entries` treats a `manual` entry with `until = null` as active until removed; other entries without `until` stay expired as today.
- `kinds.handle_unavailable` leaves an active `manual` entry unchanged: a quota or network failure reopens the ticket as today but does not replace the entry, and a readable result does not remove it.
- No hook event and no notification when a manual pause starts; its end by expiry is logged and emits `provider_resumed` like any pause.

*Alternative:* let an automatic pause replace a manual one when it ends later. Rejected: the human's decision would silently change class and end; the manual pause already blocks the provider.

### 5. Dispatch pause

`orch pause --all [--for … | --until …] [--reason TEXT]` writes the top-level state field `dispatch_pause = {"by", "since", "until", "reason"}` with the same parsing as Decision 4. A bare `orch pause` without provider and without `--all` exits 2 with the usage. While `dispatch_pause` is active, `orch run`:
- starts no ticket (no agent run and no agentless kind such as `delegate` or `openspec-archive`): `next_ticket` returns nothing;
- starts no approval summary run (`_summarize_waiting` returns at once);
- continues the merge pass with its merge gates, the gate-debt check, the expedite pruning and `pipeline.tick`, whose steps only create or watch tickets or run the release without an agent;
- logs `dispatch paused` once when it sees the pause and `dispatch resumed` once when it ends; `orch run --once` ends after the pass.

A malformed `dispatch_pause` counts as absent and is logged once.

*Alternative:* pause every configured provider. Rejected: it mixes a host decision with provider state, does not stop agentless kinds, and `orch unpause <provider>` would end a part of it.

*Alternative:* bare `orch pause` holds everything. Rejected: a typo or a forgotten argument would stop all work; `--all` makes the wide effect explicit.

### 6. Unpause, status and pending

`orch unpause <provider>` ends that provider's entry of any class; `orch unpause` without an argument ends every provider entry and the dispatch pause. Each line it prints names what ended (`unpaused <provider> (manual, set by <by>)`, `dispatch resumed`); `nothing paused` and exit 0 otherwise. `orch status` lists manual pauses with `by`, `until` (or `until orch unpause`) and the reason, a line `Dispatch paused by <by> since <since> until <until>: <reason>` when active, and `approved by <by> at <at>, merges at the next pass of orch run` next to each `ready-to-merge` ticket with an approval. `orch pending` shows the same approval line. Completion offers the configured providers for `orch pause`.

`orch pause` is refused inside an agent run like `orch unpause` and `orch approve`.

*Alternative:* a separate `orch resume` for the dispatch pause. Rejected: the user asked for `orch unpause` as the one counterpart.

### 7. Decision record

ADR-0030 records Decisions 1–6. It is not BREAKING for `orch.toml` or result files; the behaviour change of `orch approve` gets a `changed` fragment.

### Invariants

- **Branches move only through `merge_into`:** unchanged; the merge code is the same `do_merge`, now only called by `orch run`. No checkout outside orch's own is merged in.
- **Approval rules:** unchanged. Under `require_approval = true` a base-branch merge still needs `orch approve`; the approval is now bound to a tip, which is stricter than today.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** no new event; `provider_resumed` keeps its guard.
- **Untrusted data:** the reason text is human input, cleaned and cut before it is shown; no field of `approvals`, `paused` or `dispatch_pause` becomes a command or argument. The `tip` is checked against the object id pattern before use.

## Risks / Trade-offs

- An approval now takes effect up to `poll_s` later, and only while `orch run` runs. `orch approve` says so in its output.
- A forged `approvals` entry in `state.json` would let a merge proceed. Writing that file needs the user's own account (the accepted R-35 class), and the entry is bound to a tip, so it cannot cover a later agent commit.
- An open-ended manual pause can be forgotten. `orch status` lists it with who set it, and the loop logs the dispatch pause once at start and on reload of the state.
- E2e tests that call `orch approve` change: they now need one loop pass after the command.

## Migration Plan

No migration. An older `orch run` ignores the `approvals` section and `dispatch_pause`, and treats a `manual` pause with `until = null` as expired (logged once as malformed). Rollback: remove the fields from `state.json`; approvals not yet merged are given again with the old `orch approve`.

## Open Questions

None.
