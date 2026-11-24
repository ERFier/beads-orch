# Design

Amends: ADR-0019 D1 (besides the merge commit of `merge_into`, `GitVcs.move_branch` may move a base, integration or release branch back to orch's own pre-run head after a foreign move during a change security review), ADR-0165 D4 (the review worktree is guarded, not only discarded; a keyed ticket below the epic that orch did not file holds the epic instead of counting as a late child).

## Context

- **The review worktree shares the refs.** `_change_review_worktree` runs `git worktree add --detach <path> refs/heads/<branch>` in `repo_path(db)`. A linked worktree shares `refs/` with the main repo, so every ref write in it is a write to the repo. ADR-0165 D4 says "any change the agent makes there is discarded with the worktree", which holds for files and commits, not for refs. The threat model accepts ref writes by a deliberate agent as the R-35 class for every agent run (R-56, R-60: "orch cannot refuse unknown heads"), because a human's manual conflict merge is a legitimate move at any time.
- **The single mover.** `GitVcs.move_branch(target, new, old, allowed=…)` is the only code that moves a branch (ADR-0019, amendment beads-orch-19lt): compare-and-swap `update-ref` without a checkout, `merge --ff-only` in the one clean checkout, else `checkout` or `conflict`. `movable` allows the base branch and open records' integration branches, `release_movable` the release branch.
- **The late-children wait.** `sync_specs` computes `_late_children` (open descendants of the epic except the archive ticket and the record's review ticket). While it is not empty, the change logs `waiting for open tickets below <epic>` and stores `waiting_for`; nothing else happens. The adoption check of REQ-248 (f) runs only after the wait, when orch files a round, so it never sees a keyed ticket below the epic.
- **Parallel jobs.** With `max_parallel > 1`, a merge job into the base can run while the change security review runs (merges into different targets may run at once), so the base can legitimately move during the review.

## Decisions

### Decision 1: Detect by comparing heads around the run (REQ-782)

Right before `run_agent`, inside the review worktree context, orch reads the heads of the guarded branches in one `git for-each-ref` over their fully qualified names: the base branch, the integration branch of every open change record of the repo, and the release branch when `release_movable` names one. A branch that does not exist reads as absent. After `run_agent` returns or raises, before the result is read, orch reads them again. The guarded set is computed once, before the run, from orch's config and records, never from the result or the worktree.

*Rejected:* a separate clone (`git clone --shared`) or a read-only `.git` for the review. A clone hides the shared refs from the worktree but not from an agent that runs git in `repo_path(db)` itself (same uid), so it would still need the check; a read-only `.git` would also block the other runs that share it. *Rejected:* checking every branch. A human's own branches move for their own reasons and would hold reviews for nothing; only the branches orch moves feed a merge.

### Decision 2: orch's own moves during the run are recognised from an in-process log

`GitVcs.move_branch` appends `(db, target, old, new)` to an in-process, bounded log (the last 1,000 moves) on every successful move. A guarded head that changed between the two reads is orch's when a chain of logged moves of that branch leads from the first head to the second; anything else is a foreign move. A restart of orch ends the run, so the log never needs to outlive the process.

*Rejected:* the reflog message (`orch: merge …`). An agent writes the same message with `update-ref -m`. *Rejected:* pausing merges into the guarded branches while the review runs. It would stall the pool for the length of an Opus run. *Rejected:* accepting any new head that contains the old one. An agent's `branch -f feature/x HEAD` after a commit is exactly such a fast-forward.

### Decision 3: Discard, restore through the single mover, and hold (REQ-783)

On at least one foreign move:

- the result is not read: no record change, no planning ticket, no new threat, no close of the review ticket; the attempt does not count toward `max_attempts`;
- for each foreign move where both heads exist, orch calls `move_branch(target, new=<head before>, old=<head after>, allowed=<movable or release_movable>, message="orch: restore after change security review <rid>")`. Without a checkout this is a compare-and-swap rewind; with exactly one clean checkout the fast-forward of a rewind fails and the outcome is `checkout`, so a human's working copy is never reset. A failed swap (`conflict`) means the head moved again and is left as it is;
- a created or deleted guarded branch is named and not restored: creating or deleting branches is not a mover operation;
- orch puts `needs-human` on the review ticket and the epic with `security review: <rid> moved <branch> <old12>→<new12> (restored|not restored: <kind>), …`, at most 10 branches with the omitted count, and logs the same line. The record's `security_review` stays `open`, so after a human removes both labels the round runs again.

*Rejected:* detect and hold without restoring. The base branch would keep the agent's commit, and every merge into it while the human is away would build on it. *Rejected:* restore with `update-ref` without the old value or `branch -f`. It could overwrite a commit a human made after the agent's move. *Rejected:* restore without a hold. A foreign move during the one run that vouches for the change is a finding a human must see; the run's result is untrusted after it.

### Decision 4: Keyed tickets below the epic hold the epic (REQ-784)

`_late_children` gets the epic's open descendants with their descriptions (the rows `open_issues` already returns). A row is *keyed* when it carries, by the line match `ensure_ticket` uses, an orch-key `security-review:<db>:<key>:<n>` or `security-fixes:<db>:<key>:<n>` of this change (any `n`). The record's review ticket and planning ticket stay skipped as today. For any other keyed row:

- when the change has a next round to file (round 1 without a `security_review`, `round + 1` when its status is `changes_requested` or `held`) and the row passes `changesecurity.keyed_row_ok` for that round's key, title and labels, it is not a late child: the filing step adopts it under REQ-248 (f), which covers orch's own ticket left by a crash between filing and storing;
- otherwise orch logs `changesecurity.foreign_log(<key>, <id>)` and puts `needs-human` on the epic with `changesecurity.foreign_why(<id>, <key>)` unless the epic already carries it (the `_hold_foreign_review` rule, no spam), and the row stays a late child, so the change keeps waiting and nothing is stored.

When a human closes the decoy and removes `needs-human`, the wait ends as today.

*Rejected:* leaving the wait silent and only documenting it (the candidate's other option). A stall with no `needs-human` is invisible in `orch pending`, and R-214 rates it as the same loss as an adopted decoy. *Rejected:* closing or reparenting the decoy. orch closes only tickets it filed; a human decides about a ticket an agent made.

### Decision 5: An ADR, because the branch-move rule and the review's isolation contract change

ADR-0189 records Decisions 1–4. It outlives the change: it widens AGENTS.md's rule "moves a base branch or an integration branch only by the merge commit of `merge_into`" by one case (the restore of Decision 3) and changes the review's isolation contract of ADR-0165 D4. AGENTS.md's non-negotiable gets the restore as a named exception in the same change.

## Invariants touched

- **No push, no tag:** untouched. The review path creates and moves no tag and pushes nothing.
- **Branch moves only through `merge_into`:** widened by exactly one case (Decision 3): a compare-and-swap through `GitVcs.move_branch` back to a head orch read itself before the run, only for a branch `movable` or `release_movable` allows, never `-f`, never under a dirty checkout, never a create or delete. ADR-0189 and AGENTS.md name it.
- **Hooks never stop the loop:** no hook event is added. The snapshot, the check, each restore and each hold catch and log their errors; a failed snapshot is a failed run (`env`) before the agent starts; a failed second read counts as a foreign move of unknown branches (`not restored: unread`) and holds.
- **Agent output is untrusted:** the guard reads only git and orch's records; branch names come from config and the record, the heads from `for-each-ref`. Decision 4 reads the description only for orch's own key line, and the hold reason names ids and the key orch computed, never ticket text.

## Interaction with review-severity-policy

The unmerged change `review-severity-policy` changes `_handle_change_review` (how the result is decided). This change acts before the result is read, in `_run_change_review`; a foreign move skips the result handling of either version. The two edit neighbouring code; whichever merges second rebases.

## Risks

- **False holds.** A human who moves the base or an integration branch while a change security review runs gets a held review and, where no checkout has the branch, an undone move. Rare (the review is one run per round), visible (the reason names the move and the old head), and recoverable (`git update-ref` to the named head, then remove `needs-human`). The guide page says not to move those branches by hand while a change security review runs.
- **An agent that moves a branch and moves it back** within the run is not detected; nothing changed, so nothing is lost.
- **A deliberate agent outside the change security review** can still move branches (R-35/R-60 class, unchanged).
