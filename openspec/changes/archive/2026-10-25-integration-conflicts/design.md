# Design

## Context

How orch handles a base conflict today (snapshot of `develop` at `2f722d1`):

- **`gitops.sync_integration(db, k, rec)`.** Callers: `ticket_worktree` before a member's first worktree, `do_merge` before a member merge, and `_merge_change` before the change merge.
  - If `refs/heads/<base>` is an ancestor of `refs/heads/<name>`, it clears `rec["conflict"]`, removes `needs-human` from the epic, logs `<k>: base conflict resolved` and returns `ok`.
  - Otherwise it creates the detached worktree `_change_worktree(db, name)` (`C.wt_root/<db>/_change-<name>`, confined), runs `git merge --no-edit -m "Merge branch '<base>' into <name>" refs/heads/<base>` and publishes a clean result by `_move_branch` (compare-and-swap).
  - On a conflict it runs `unmerged_paths`, then `git merge --abort`. When the paths changed, it sets `rec["conflict"] = paths` and calls `needs_human(epic, "Merging … by hand; orch continues when <name> contains <base>.")`. The worktree is always removed.
- **The hold.** `held_change(db, tid, s)` returns the record while it has `conflict` or `blocked`. It is checked by:
  - `loop.next_ticket` (dispatch);
  - `_merge_approved` and `_merge_pending_ready` (merges);
  - `ticket_worktree` (returns `None`);
  - `do_merge` of a member (wait kind `change`).

  `check_changes(s)` runs once per pass and clears the hold once the base is an ancestor again.
- **ADR-0018 for ticket attempts.** `process_work` calls `sync_with_base(db, path, base=ticket_base, leave_conflict=True)`. A conflicting merge stays in progress, and the finding names its paths. After the run:
  - `unresolved_merge` fails the attempt (`base merge not resolved: …`);
  - `commit_all` concludes the merge while `MERGE_HEAD` exists;
  - `ensure_base` sends the ticket back if the base moved and conflicts.

  For a member ticket, `ticket_base` is the integration branch, so the base branch itself is never merged in a ticket worktree.
- **Member merge.** `do_merge` checks open descendants, the hold and `sync_integration`, then runs `ensure_base(target)` and the merge gate with `scope="integration"` (`integration_test_command`, `ORCH_GATE_CHANGED` against the target), then `merge_into(branch, target)`. Member merges never wait for approval (ADR-0019 Decision 4).
- **Reviews.** `process_work` creates the review ticket with `root_of(tid)` as parent, so a member's review sits below the epic and is held with the change. `kinds.review_prompt` builds the review input, identically in every round (ADR-0036).
- **Plan records.** `specs._late_children` makes the change merge wait for every open descendant of the epic. A ticket created below the epic is therefore part of the change, without being in `rec["tickets"]`.

## Goals / Non-Goals

**Goals:**
- A mechanical base conflict on an integration branch is resolved without a human, by an agent run that is gated, reviewed and journaled like other work.
- The human sees only what the agent cannot do: a decision between incompatible behaviours, or a bound reached.
- No new way for agent output to reach a branch: the resolution travels on a ticket branch and enters the integration branch only through the existing member merge.

**Non-Goals:**
- Conflicts of a member's own branch (ADR-0018 already covers them).
- Conflicts in delegated multi-repo work packages.
- Question routing and triage (change `question-triage`).
- Parallel dispatch.
- Approval rule changes.

## Decisions

### 1. A resolution ticket below the epic, not a direct run in orch's change worktree

On a conflict with a configured role, `sync_integration` creates one ticket:
- `bd_create(db, "Merge <base> into <name>", <description>, ["role:<role>", <epic's change: label>], <epic priority, else 2>, parent=<epic>, type="task")`;
- its id goes into the new record field `rec["conflict_ticket"]`;
- the log line is `<k>: base conflict in <paths> → <tid> (<role>)`.

The ticket is a normal member of the change: it is a descendant of the epic, `specs._late_children` makes the change merge wait for it, and `ticket_base` is the integration branch.

*Rejected:* a direct agent run in `_change_worktree` whose result orch publishes with `_move_branch`. That worktree is temporary: it is created and removed in one call. A run there would need its own attempt counter, question handling, restart recovery, journal entries and review, which a ticket already has. Above all, orch would move the integration branch from agent output with no review and no gate. The ticket path reuses every bound and channel and keeps the rule that agent output reaches a shared branch only by a gated, reviewed merge.

### 2. The ticket branch starts from the integration branch; each attempt merges the base branch with the conflict left in progress

`process_work` computes the merge source as `merge_base = base_of(db)` for a resolution ticket (found through `gitops.resolution_of(db, tid, s)`) and as `ticket_base` for every other ticket. It uses `merge_base` in three places:
- the start-of-attempt `sync_with_base(..., leave_conflict=True)`;
- its finding;
- the post-run `ensure_base`.

For everything else the ticket keeps `base = ticket_base`: `$BASE`, the "no change" check, the review base and the merge target. orch commits the resolved merge with `commit_subject(..., reason=f"Merge branch '{base}' into {name}")` while `MERGE_HEAD` exists. `unresolved_merge` and the send-back rules of ADR-0018 apply unchanged. Because each attempt merges the *current* base, a base that moves during the resolution is merged in the next attempt.

*Rejected:*
- (a) Starting the branch from the base and merging the integration branch into it. The merge's first parent would then be the base, so the integration branch's first-parent history would jump to `develop`. "Ours" and "theirs" would also be reversed against what the agent and the reviewer expect.
- (b) Letting `sync_integration` leave its own conflicted merge for the agent. That worktree belongs to one orch call (Decision 1).

### 3. Only the resolution ticket and its review pass the hold

`held_change(db, tid, s)` returns `None` for `tid == rec["conflict_ticket"]` and for a review ticket whose `s["reviews"]` entry points to it. `ticket_worktree` skips `sync_integration` for the resolution ticket, which would only report the same conflict. `do_merge` of the resolution ticket skips the record's `conflict` check and `sync_integration`, then follows the normal member path. All other members stay held. `next_ticket`, `_merge_approved` and `_merge_pending_ready` need no change, because they ask `held_change`.

*Rejected:* releasing the whole change during the resolution. Members merged into the integration branch meanwhile would move the target under the resolution branch, and its merge could conflict again. The hold keeps the change consistent and costs nothing, because members could not merge before the resolution anyway.

### 4. A resolution is reviewed against git's automatic merge

New `gitops.auto_merge(db, ours, theirs) -> tuple[str, list[str]] | None`. It creates the detached worktree `C.wt_root/<db>/_automerge-<name>` (confined like `_change_worktree`, removed in a `finally`) at `ours` and runs `git merge --no-commit --no-ff <theirs>`. It records `unmerged_paths`, then runs `git add -A` and `git write-tree`. It returns the tree id with conflict markers in the conflicted files, plus the conflicted paths. It returns `None` on any git failure. It moves no ref.

`process_review` of a resolution ticket computes:
- `ours = refs/heads/<integration branch>`;
- `theirs = git merge-base <HEAD> refs/heads/<base>`, the newest base commit the branch contains;
- `auto_merge(db, ours, theirs)`.

It passes the `## Merge resolution` section to `review_prompt`. The section says what the ticket merges and that the base's own commits were reviewed when they reached the base. It names the tree id with the command `git diff <tree> HEAD`. It lists the differing paths (`git diff --name-only --no-renames -z <tree> HEAD`) as `Conflicted:` and `Beyond the conflict:`. Each path is cleaned with `one_line`, and at most 20 are shown per list. With `None` the section says that the automatic merge could not be built and that the reviewer reviews the full diff of the conflicted paths. Paths beyond the conflict are also logged. The section depends only on refs and commits, so ADR-0036's equality of the prompt across rounds still holds.

*Rejected:*
- (a) No special review input. `git diff $BASE...HEAD` of a resolution branch is the whole base delta since the fork, so a smuggled line would hide among already-reviewed commits.
- (b) Blocking every change beyond the conflicted paths. The common semantic fix, such as a call site of a function the other side renamed, lies in a cleanly merged file. Blocking it would send exactly the cases this change targets back to the human.
- (c) `git show --remerge-diff` (git ≥ 2.36) or `git merge-tree --write-tree` (git ≥ 2.38, already rejected in ADR-0019). Both need newer git than orch requires today, and the first is only a reviewer instruction, not data orch can log.

### 5. The review is required, and the role is checked at load

`config` checks `integration_conflict_role` at load and on reload. The value must be a string. A non-empty value must name a `[roles.*]` with `kind = "work"`, the repo's `level`, a non-empty `review_role` and `run_tests` not `false`. Otherwise it raises `ConfigError("orch.toml: [repos.<db>] integration_conflict_role <v!r> must name a [roles.*] with kind = \"work\", level <level!r>, a review_role and run_tests not false")`. A ticket labelled `security-sensitive` still goes to `security_review_role` as today. orch does not add that label itself.

*Rejected:* an optional review, or a review only when paths beyond the conflict exist. A conflicted file can carry arbitrary new code too, so every resolution is reviewed. The approval of the change merge into the base still follows `require_approval`, so with `true` the human still sees the whole change once.

### 6. Off by default

The key defaults to `""`, which is exactly today's hand-merge path. The key is allowed without `integration_branches = true`, because a change that started on an integration branch keeps it after the key is turned off (ADR-0019 Decision 3).

*Rejected:* on by default with a built-in role. orch cannot know which tool and review role a workspace wants. An upgrade would also start agent runs (cost) and new code paths into integration branches unasked. ADR-0019 rejected "integration branches always on" for the same reason. This repo turns the feature on in its Workflow follow-up, in line with the self-supervision goal.

### 7. Semantic conflicts are questions; bounds are the existing per-ticket bounds

The resolver asks when both sides change behaviour incompatibly. It uses `--answerer opus` when the specs, ADRs or decisions of the two changes decide which behaviour wins, and `--answerer human` only for a product decision. It reports `failed` when it cannot proceed. The ticket then waits, or counts a failed attempt, through the existing paths. The bounds are the `[general]` keys `max_attempts`, `max_sendbacks` and `max_review_rounds` with the role's `escalate_to` chain. They end in `needs-human` on the resolution ticket, never on the epic. orch adds no new key, no result-file status and no hook event.

*Rejected:*
- a result status `semantic` (a result-file contract change for a case the question channel already carries);
- a separate `max_conflict_attempts` (a second, overlapping bound).

### 8. One resolution ticket per conflict episode; hand merges and closed tickets end the episode

`rec["conflict_ticket"]` is in one of three states:
- absent: no ticket yet;
- a ticket id;
- `""`: fallen back to the human.

`sync_integration` creates a ticket only when the field is absent and the key is set. If `bd_create` raises, it calls today's `needs_human` and logs the error.

`check_changes` handles the end of an episode:
- **Base contained again.** It clears `conflict` and `conflict_ticket` as today. If the ticket is still open, because a human merged by hand, it closes the ticket with `Not needed: <name> contains <base> (merged by hand)`, closes its open review ticket and drops the `s["reviews"]` entry, then removes its worktree and branch through `remove_worktree`.
- **Ticket closed, conflict still there.** It sets `conflict_ticket = ""` and calls `needs_human(epic, <hand-merge text> + " Resolution ticket <tid> was closed without a merge.")` once.

A later episode, after the hold cleared, may create a new ticket.

*Rejected:* creating a new ticket whenever the previous one closes. A human closing the ticket would start another agent run each pass, which is a loop with no bound.

### 9. The change merge waits while a resolution ticket is open

`do_merge` of a change epic returns `(False, "Change <k> is resolving a base conflict in <tid>; the merge waits.", "change")` before the open-descendants check whenever `rec["conflict_ticket"]` names an open ticket. Otherwise `orch approve <epic>` would report the resolution ticket as an open child and hold the epic with `needs-human`. The loop's merge pass already skips the epic through `held_change`.

*Rejected:* letting the `children` hold stand. That would add a routine human stop, which this change exists to remove.

### 10. Status line

`cmd_status` appends `; resolving in <tid>` to `held — base conflict in <paths>` while `conflict_ticket` is a non-empty id.

*Rejected:* a separate status block. The Changes line already names the hold.

## Invariants touched

- **No push.** Not touched.
- **Branch moves only through `merge_into`.** Not widened. The resolution reaches the integration branch only by the member merge (`ensure_base`, integration gate, `merge_into`, compare-and-swap). `sync_integration`'s own clean-merge publishing is unchanged. `auto_merge` runs `git merge` only in a detached, orch-owned, confined worktree and moves no ref. orch still never runs `git merge` in a checkout it does not own.
- **Hooks never stop the loop.** No new event. `needs_human`, `ticket_done` and `merged` are emitted as before, also for the resolution ticket.
- **Agent output is untrusted data.** The resolver writes only to its own ticket branch. Its result file is read with the known fields of a work result. The ticket description is orch's text, and the conflicted paths are cleaned and stay inline after orch's text, so no line can start with `TEST:` (security model: only a `TEST:` line is executed). The review section's paths come from `git diff` of agent-written trees and are cleaned and cut. They are data, never arguments: `auto_merge` passes only commit and tree ids.
- **Backwards compatibility.** The key is optional and defaults to today's behaviour. Older versions ignore `conflict_ticket`. If a workspace downgrades with a ticket open, it keeps an ordinary member ticket under a held change; the human merges by hand and closes it.

## Interaction with `question-triage` (ADR-0037, proposed in parallel)

The resolver's semantic-conflict questions use the normal `orch ask` channel with `--answerer opus` or `--answerer human` (Decision 7). Whatever `question-triage` decides about routing, reusing earlier answers, or triage before `needs-human` applies to these questions as it does to any work ticket's question. This change neither depends on it nor designs it. A question to the human about which behaviour wins is a product decision, which that change keeps with the human. Both changes touch only the `needs-human` of their own tickets. This change adds no `needs-human` path besides the epic fallback of Decision 8, which only re-uses today's text.

## Risks / Trade-offs

- **[A resolution that compiles but changes behaviour silently]** → The required review gets the exact resolution delta (Decision 4). The attempt gate and the integration-scope merge gate run. The change merge gate runs the full suite before the base is touched.
- **[Agent cost for trivial conflicts]** → One work run, one review and two gates per conflict episode. The three observed cases were append conflicts, which a Sonnet-class tool resolves in one run. The key is opt-in.
- **[The base moves often during a long resolution]** → Each attempt merges the current base (Decision 2). A post-run conflict is a send-back, bounded by `max_sendbacks`.
- **[`auto_merge` differs from what the agent saw]** → Both use the same `git merge` of the same commits with the repo's git config. If the base moved, `theirs` is the base commit the branch actually contains, so the tree matches the reviewed head.
- **[Unreferenced tree objects from `auto_merge`]** → These are loose objects that `git gc` prunes. Nothing references them.
- **[A downgraded orch with an open resolution ticket]** → It stays a held member (Invariants). The ADR documents this.

## Migration Plan

- Without `integration_conflict_role`, nothing changes after the upgrade.
- To turn the feature on, add a work role with a tool that can edit files and run `git add`, a `review_role` and `escalate_to` as wanted. Then set `[repos.<db>] integration_conflict_role` to it. The next conflict creates a resolution ticket. A conflict already held when the key is set is still waiting for a hand merge. It has no `conflict_ticket` field, so the next `sync_integration` call with a conflict would create one. However, `sync_integration` is not called for a held change. The existing hold therefore stays with the human until it is merged by hand. This is accepted, and the ADR records it.
- Rollback: remove the key. An open resolution ticket is closed by hand, and the hold goes back to the hand merge.
