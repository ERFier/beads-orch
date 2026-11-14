# ADR-0038: Integration conflicts — an agent resolves a base conflict through a reviewed resolution ticket

Status: Accepted · Date: 2026-10-25 · Amends ADR-0019 (the out-of-scope item "a ticket that resolves a base conflict on the integration branch") · Builds on ADR-0018 (conflicted base merge left in progress for the agent, `unresolved_merge`, `ensure_base`), ADR-0019 (`sync_integration`, `merge_into`, the change hold), ADR-0036 (round-independent review input) and the project decision of 2026-10-24 (orch supervises itself)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0140](0140-merge-service-rest.md) (D4): auto merge is Vcs.auto_merge via MergeService.preview; merge kind resolution; [ADR-0181](0181-gate-command-only-from-metadata.md) (D1). Edited in place: 2026-11-06: D4 note on ADR-0140.

## Context

**Every base conflict on an integration branch stops the change until a human merges by hand.** `gitops.sync_integration` merges the base branch into `feature/<change>` in an orch-owned temporary worktree. On a conflict it aborts the merge, stores the paths in `rec["conflict"]`, holds every ticket of the change and puts `needs-human` on the epic: "Merging develop into feature/<change> conflicts in: <paths>. Merge it into feature/<change> by hand; orch continues when feature/<change> contains develop." The orch console log of this repo shows three such stops:

- 2026-10-17, `feature/run-journal`, `docs/decisions.md`: held 19:07:40, resolved 19:21:11 (hand merge `b3132f8`).
- 2026-10-22, `feature/agent-prompt-rules`, `docs/decisions.md`: held 20:10:24, resolved 21:16:53 (hand merge `1b97283`), a hold of 66 minutes.
- 2026-10-24, `feature/review-quality`, `tests/affected.py`: held 23:41:44, resolved 23:43:10 (hand merge `cca8dc2`). Both sides had added one `READERS` line at the same place. The resolution kept both lines, sorted. A supervisor session made it in a temporary worktree.

All three were mechanical: both sides appended at the same place in a list file. Each needed an outside session. More parallel work (candidate `beads-orch-dxl`) makes them more frequent.

**Ticket branches already have an agent path; the integration branch has none.** For a ticket attempt, ADR-0018 leaves the conflicted base merge in progress in the attempt worktree, tells the agent, and fails the attempt when the merge is still unresolved. ADR-0019 listed a ticket that resolves a base conflict on the integration branch as out of scope. The project decision of 2026-10-24 calls a mechanical merge conflict a gap in orch, not a normal human stop. The change takes the candidate `beads-orch-7gdd`.

**Cause** (develop at 2f722d1):

- **`gitops.sync_integration(db, k, rec)`.** Its callers are `ticket_worktree` before a member's first worktree, `do_merge` before a member merge, and `_merge_change` before the change merge. If `refs/heads/<base>` is an ancestor of the integration branch, it clears `rec["conflict"]` and the epic's `needs-human`, logs `base conflict resolved` and returns `ok`. Otherwise it runs `git merge` in the detached worktree `_change_worktree(db, name)` and publishes a clean result by `_move_branch` (compare-and-swap). On a conflict it records `unmerged_paths`, aborts the merge, sets `rec["conflict"]`, and calls `needs_human` on the epic. The worktree is always removed.
- **The hold.** `held_change(db, tid, s)` returns the record while it has `conflict` or `blocked`. `loop.next_ticket`, `_merge_approved`, `_merge_pending_ready`, `ticket_worktree` and the member `do_merge` ask it. `check_changes(s)` clears the hold once the base is an ancestor again.
- **Ticket attempts.** `process_work` calls `sync_with_base(..., leave_conflict=True)`. After the run `unresolved_merge` fails the attempt, `commit_all` concludes the merge while `MERGE_HEAD` exists, and `ensure_base` sends the ticket back if the base moved and conflicts. For a member, `ticket_base` is the integration branch, so the base branch itself is never merged in a ticket worktree.
- **Member merge and reviews.** `do_merge` runs `ensure_base(target)`, the merge gate with `scope="integration"` and `merge_into`. A member's review ticket sits below the epic (`root_of`) and is held with the change. `specs._late_children` makes the change merge wait for every open descendant of the epic.

This ADR records Decisions 1–10 of `openspec/changes/integration-conflicts/design.md`, their rejected alternatives, the invariants, the interaction with question triage and the risks. The requirement numbers are assigned here, in spec order, as the next free numbers after the parallel change `question-triage` (REQ-212 to REQ-219). The modified requirements keep their existing numbers and extend their existing tests:

- `specs/integration-conflicts` (new; REQ-220 to REQ-231);
- `specs/change-integration` (modified requirement "The integration branch follows the base branch"; REQ-105);
- `specs/role-catalog` (modified requirement "Which roles the catalog lists"; REQ-162).

**Contract changes:**

- New optional `orch.toml` key `[repos.<db>] integration_conflict_role` (string, default `""`).
- New state field `conflict_ticket` in an integration record of `s["specs"]`.
- New bundled prompt `merge-resolver.md` with the role marker `**merge resolver**` in its first line.
- `tests/fakes/agent` gets a matching behaviour, controlled by `FAKE_RESOLVER`.
- A new `orch status` suffix on a held change's line.
- No new kind, result-file field, hook event, label, placeholder or CLI command.
- One `added` changelog fragment.
- Not BREAKING for `orch.toml`, state or result files.

## Decision

### 1. A resolution ticket below the epic, not a direct run in orch's change worktree (design Decision 1; REQ-221, REQ-222)

On a conflict with a configured role, `sync_integration` creates one ticket:

- `bd_create(db, "Merge <base> into <name>", <description>, ["role:<role>", <epic's change: label>], <epic priority, else 2>, parent=<epic>, type="task")`;
- its id goes into `rec["conflict_ticket"]`;
- the log line is `<k>: base conflict in <paths> → <tid> (<role>)`.

The ticket is a normal member of the change: it is a descendant of the epic, `specs._late_children` makes the change merge wait for it, and `ticket_base` is the integration branch. Its description is orch's text only: the base, the integration branch, both head commit ids and the conflicted paths. Each path is cleaned with `one_line` and stands inline after orch's text, so no line starts with `TEST:`.

*Rejected:* a direct agent run in `_change_worktree` whose result orch publishes with `_move_branch`. That worktree is temporary, created and removed in one call. A run there would need its own attempt counter, question handling, restart recovery, journal entries and review, which a ticket already has. The ticket path reuses every bound and channel. Above all, orch would move the integration branch from agent output with no review and no gate.

### 2. The ticket branch starts from the integration branch; each attempt merges the base branch with the conflict left in progress (design Decision 2; REQ-224)

`process_work` computes the merge source as `merge_base = base_of(db)` for a resolution ticket (found through `gitops.resolution_of(db, tid, s)`) and as `ticket_base` for every other ticket. It uses `merge_base` in three places: the start-of-attempt `sync_with_base(..., leave_conflict=True)`, its finding, and the post-run `ensure_base`. For everything else the ticket keeps `base = ticket_base`: `$BASE`, the "no change" check, the review base and the merge target. While `MERGE_HEAD` exists, orch commits the resolved merge with the subject `Merge branch '<base>' into <integration branch>`. `unresolved_merge` and the send-back rules of ADR-0018 apply unchanged. Each attempt merges the current base, so a base that moves during the resolution is merged in the next attempt.

*Rejected:*
- (a) Starting the branch from the base and merging the integration branch into it. The merge's first parent would then be the base, so the integration branch's first-parent history would jump to `develop`, and "ours" and "theirs" would be reversed against what the agent and the reviewer expect.
- (b) Letting `sync_integration` leave its own conflicted merge for the agent. That worktree belongs to one orch call (Decision 1).

### 3. Only the resolution ticket and its review pass the hold (design Decision 3; REQ-223)

`held_change(db, tid, s)` returns `None` for `tid == rec["conflict_ticket"]` and for a review ticket whose `s["reviews"]` entry points to it, and for a question ticket whose open question blocks it (`q_all`: `blocks == conflict_ticket`); otherwise the resolution ticket's own question would wait behind the hold and both would wait forever (beads-orch-js9i). `ticket_worktree` skips `sync_integration` for the resolution ticket, which would only report the same conflict. `do_merge` of the resolution ticket skips the record's `conflict` check and `sync_integration`, then follows the normal member path. All other members, and questions that block other members, stay held. `next_ticket`, `_merge_approved` and `_merge_pending_ready` need no change, because they ask `held_change`.

*Rejected:* releasing the whole change during the resolution. Members merged into the integration branch meanwhile would move the target under the resolution branch, and its merge could conflict again. Members could not merge before the resolution anyway.

### 4. A resolution is reviewed against git's automatic merge (design Decision 4; REQ-225, REQ-226)

**Reaching the integration branch.** A resolution ticket is reviewed. It reaches the integration branch only through the member merge: `ensure_base`, the integration-scope merge gate and `merge_into` (compare-and-swap). Once the integration branch contains the base, `check_changes` clears the hold and logs `base conflict resolved`.

**The review input.** New `gitops.auto_merge(db, ours, theirs) -> tuple[str, list[str]] | None`. It creates the detached worktree `C.wt_root/<db>/_automerge-<name>` (confined like `_change_worktree`, removed in a `finally`) at `ours` and runs `git merge --no-commit --no-ff <theirs>`. It records `unmerged_paths`, then runs `git add -A` and `git write-tree`. It returns the tree id with conflict markers in the conflicted files, plus the conflicted paths, or `None` on any git failure. It moves no ref.

`process_review` of a resolution ticket computes `ours = refs/heads/<integration branch>`, `theirs = git merge-base <HEAD> refs/heads/<base>` (the newest base commit the branch contains) and `auto_merge(db, ours, theirs)`. It passes a `## Merge resolution` section to `review_prompt`:

- it says what the ticket merges and that the base's own commits were reviewed when they reached the base;
- it names the tree id with the command `git diff <tree> HEAD`;
- it lists the differing paths (`git diff --name-only --no-renames -z <tree> HEAD`) as `Conflicted:` and `Beyond the conflict:`, each cleaned with `one_line` and at most 20 per list;
- with `None` it says the automatic merge could not be built and that the reviewer reviews the full diff of the conflicted paths;
- paths beyond the conflict are also logged.

The section depends only on refs and commits, so ADR-0036's equality of the prompt across rounds holds.

*Rejected:*
- (a) No special review input. `git diff $BASE...HEAD` of a resolution branch is the whole base delta since the fork, so a smuggled line would hide among already-reviewed commits.
- (b) Blocking every change beyond the conflicted paths. The common semantic fix, such as a call site of a renamed function, lies in a cleanly merged file. Blocking it would send exactly the targeted cases back to the human.
- (c) `git show --remerge-diff` (git ≥ 2.36) or `git merge-tree --write-tree` (git ≥ 2.38, already rejected in ADR-0019). Both need newer git than orch requires, and the first is only a reviewer instruction, not data orch can log.

*Amendment 2026-11-06:* amended by [ADR-0140](0140-merge-service-rest.md) Decision 3: the automatic merge is `Vcs.auto_merge`, run by `MergeService.preview` (`gitops.auto_merge` is removed), and the resolution merge has its own kind `resolution`.

### 5. The review is required, and the role is checked at load (design Decision 5; REQ-220)

`config` checks `integration_conflict_role` at load and on reload. The value must be a string. A non-empty value must name a `[roles.*]` with `kind = "work"`, the repo's `level`, a non-empty `review_role` and `run_tests` not `false`. Otherwise it raises `ConfigError("orch.toml: [repos.<db>] integration_conflict_role <v!r> must name a [roles.*] with kind = \"work\", level <level!r>, a review_role and run_tests not false")`: exit 2 at start, and a reload keeps the previous configuration. A ticket labelled `security-sensitive` still goes to `security_review_role` as today; orch does not add that label itself.

*Rejected:* an optional review, or a review only when paths beyond the conflict exist. A conflicted file can carry arbitrary new code too, so every resolution is reviewed. The approval of the change merge into the base still follows `require_approval`.

### 6. Off by default (design Decision 6; REQ-220)

The key defaults to `""`, which is exactly today's hand-merge path. The key is allowed without `integration_branches = true`, because a change that started on an integration branch keeps it after the key is turned off (ADR-0019 Decision 3).

*Rejected:* on by default with a built-in role. orch cannot know which tool and review role a workspace wants. An upgrade would also start agent runs (cost) and new code paths into integration branches unasked. ADR-0019 rejected "integration branches always on" for the same reason. This repo turns the feature on in its Workflow follow-up.

### 7. Semantic conflicts are questions; bounds are the existing per-ticket bounds (design Decision 7; REQ-227, REQ-230)

The bundled `merge-resolver.md` (first line contains `**merge resolver**`) tells the agent to:

- resolve the merge in progress, keeping the intent of both sides;
- neither commit nor abort the merge, and run no test suite, because orch's gate follows;
- change other files only when the merged code needs it, and name them in its summary;
- ask when both sides change behaviour incompatibly: `--answerer opus` when the specs, ADRs or decisions of the two changes decide which behaviour wins, `--answerer human` only for a product decision.

It reports `failed` when it cannot proceed. The ticket then waits, or counts a failed attempt, through the existing paths. The bounds are the `[general]` keys `max_attempts`, `max_sendbacks` and `max_review_rounds` with the role's `escalate_to` chain. They end in `needs-human` on the resolution ticket, never on the epic. The first line is recorded in `FIRST_LINES`, and the fake agent recognises it with `FAKE_RESOLVER` (`union` default, `leave`, `ask`, `extra`).

*Rejected:*
- a result status `semantic` (a result-file contract change for a case the question channel already carries);
- a separate `max_conflict_attempts` (a second, overlapping bound).

### 8. One resolution ticket per conflict episode; hand merges and closed tickets end the episode (design Decision 8; REQ-221, REQ-227, REQ-228)

`rec["conflict_ticket"]` is absent (no ticket yet), a ticket id, or `""` (fallen back to the human). `sync_integration` creates a ticket only when the field is absent and the key is set. If `bd_create` raises, it calls today's `needs_human` and logs the error. `check_changes` handles the end of an episode:

- **Base contained again.** It clears `conflict` and `conflict_ticket` as today. If the ticket is still open, because a human merged by hand, it closes the ticket with `Not needed: <name> contains <base> (merged by hand)`, closes its open review ticket, drops the `s["reviews"]` entry and removes its worktree and branch through `remove_worktree`.
- **Ticket closed, conflict still there.** It sets `conflict_ticket = ""` and calls `needs_human(epic, <hand-merge text> + " Resolution ticket <tid> was closed without a merge.")` once.

A later episode, after the hold cleared, may create a new ticket.

*Rejected:* creating a new ticket whenever the previous one closes. A human closing the ticket would start another agent run each pass, which is a loop with no bound.

### 9. The change merge waits while a resolution ticket is open (design Decision 9; REQ-229)

`do_merge` of a change epic returns `(False, "Change <k> is resolving a base conflict in <tid>; the merge waits.", "change")` before the open-descendants check whenever `rec["conflict_ticket"]` names an open ticket. Otherwise `orch approve <epic>` would report the resolution ticket as an open child and hold the epic with `needs-human`. The loop's merge pass already skips the epic through `held_change`.

*Rejected:* letting the `children` hold stand. That would add a routine human stop.

### 10. Status line (design Decision 10; REQ-231)

`cmd_status` appends `; resolving in <tid>` to `held — base conflict in <paths>` while `conflict_ticket` is a non-empty id.

*Rejected:* a separate status block. The Changes line already names the hold.

### The modified requirements (REQ-105, REQ-162)

- **REQ-105, "The integration branch follows the base branch".** A conflict goes to the human (`needs-human` on the epic with the paths) only while `integration_conflict_role` is empty. Otherwise it goes to a resolution ticket, and the epic gets no `needs-human`.
- **REQ-162, "Which roles the catalog lists".** `$ROLES` leaves out every role named by a repo's `integration_conflict_role`, like the pipeline's `propose_role`.

### Interaction with ADR-0037 (`question-triage`)

The resolver's semantic-conflict questions use the normal `orch ask` channel with `--answerer opus` or `--answerer human` (Decision 7). Whatever ADR-0037 decides about routing, reusing earlier answers or triage applies to these questions as it does to any work ticket's question: `question_triage` can be set on the resolver role, since it is of kind `work`. This change neither depends on ADR-0037 nor designs it. A question to the human about which behaviour wins is a product decision, which ADR-0037 keeps with the human. Both changes touch only the `needs-human` of their own tickets. This change adds no `needs-human` path besides the epic fallback of Decision 8, which re-uses today's text. Triage of the resolution ticket's own `needs-human` stop is the split-out part 4 of ADR-0037.

## Invariants touched

- **No push.** Not touched.
- **Branch moves only through `merge_into`.** Not widened. The resolution reaches the integration branch only by the member merge (`ensure_base`, integration gate, `merge_into`, compare-and-swap). `sync_integration`'s own clean-merge publishing is unchanged. `auto_merge` runs `git merge` only in a detached, orch-owned, confined worktree and moves no ref. orch still never runs `git merge` in a checkout it does not own (ADR-0019).
- **Hooks never stop the loop.** No new event. `needs_human`, `ticket_done` and `merged` are emitted as before, also for the resolution ticket.
- **Agent output is untrusted data.** The resolver writes only to its own ticket branch. Its result file is read with the known fields of a work result. The ticket description is orch's text, and the conflicted paths are cleaned and inline, so no line can start with `TEST:` (security model: only a `TEST:` line is executed). The review section's paths come from `git diff` of agent-written trees and are cleaned and cut. They are data, never arguments: `auto_merge` passes only commit and tree ids.
- **No `shell=True`, no new dependency (ADR-0004).** Git plumbing through `util.git` with argument lists, plus `pathlib`.
- **Backwards compatibility.** The key is optional and defaults to today's behaviour. Older versions ignore `conflict_ticket`. If a workspace downgrades with a ticket open, it keeps an ordinary member ticket under a held change; the human merges by hand and closes it. Not BREAKING for `orch.toml`, state or result files.
- **Prompt contract.** The first lines of all existing prompts are unchanged. The new first line is recorded in `FIRST_LINES`, and the fake agent gets the matching branch.

## Consequences and risks

- **A resolution that compiles but changes behaviour silently.** The required review gets the exact resolution delta (Decision 4). The attempt gate and the integration-scope merge gate run. The change merge gate runs the full suite before the base is touched.
- **Agent cost for trivial conflicts.** One work run, one review and two gates per conflict episode. The three observed cases were append conflicts. The key is opt-in.
- **The base moves often during a long resolution.** Each attempt merges the current base (Decision 2). A post-run conflict is a send-back, bounded by `max_sendbacks`.
- **`auto_merge` differs from what the agent saw.** Both use the same `git merge` of the same commits with the repo's git config. If the base moved, `theirs` is the base commit the branch actually contains, so the tree matches the reviewed head.
- **Unreferenced tree objects from `auto_merge`.** These are loose objects that `git gc` prunes. Nothing references them.
- **A downgraded orch with an open resolution ticket.** It stays a held member (Invariants).
- **The resolver may change files outside the conflicted paths,** so agent code can reach the integration branch through a cleanly merged file. Accepted. Mitigations: the required review gets those paths listed separately against git's automatic merge, they are logged, the attempt and integration gates run, and the change merge follows `require_approval`. Follow-up: if it happens often, a candidate routes such resolutions to `security_review_role`.
- **Security.** REQ-105 is amended (the epic gets `needs-human` only with an empty `integration_conflict_role`; the resolution ticket and its review pass the hold) and REQ-162 (f) is amended (roles named by `integration_conflict_role` are left out). The threat-model rows REQ-105, CI16 and RO4 follow in task 7.1 (ticket `beads-orch-7gdd.8`). Agent output still reaches a shared branch only by a gated, reviewed merge.

## Implementation guidance

Work packages map to `openspec/changes/integration-conflicts/tasks.md`:

- **Config key, reader and catalog exclusion** (REQ-220, REQ-162): task 2.1.
- **Prompt and fake agent** (REQ-230): task 3.1.
- **Resolution ticket, `resolution_of`, hold exemption** (REQ-221, REQ-222, REQ-223, REQ-105): task 4.1.
- **Merge source, commit subject, merge and episode handling** (REQ-224, REQ-225, REQ-227, REQ-228, REQ-229): the following gitops and kinds tickets.
- **Review section and `auto_merge`** (REQ-226) and **`orch status`** (REQ-231): their tickets in `tasks.md`.
- **Docs and the `added` fragment:** the last ticket.

## Migration

Without `integration_conflict_role`, nothing changes after the upgrade. To turn the feature on, add a work role with a tool that can edit files and run `git add`, a `review_role` and `escalate_to` as wanted, then set `[repos.<db>] integration_conflict_role` to it. The next conflict creates a resolution ticket.

**An existing hold stays with the human.** A conflict already held when the key is set has no `conflict_ticket` field, and `sync_integration` is not called for a held change. The hold therefore stays with the human until it is merged by hand. This is accepted.

Rollback: remove the key. An open resolution ticket is closed by hand, and the hold goes back to the hand merge.
