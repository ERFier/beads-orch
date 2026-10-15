# Design

## Context

See proposal.md (Why). The relevant current code (after `sendback-integrity`):

- **`gitops.worktree(db, i, st)`** creates `<prefix>/<id>-<slug>` with `git worktree add -b <branch> <path> base_of(db)`. `st["branch"]` is set only there.
- **`ensure_base(db, path)`** (base-sync) checks `merge-base --is-ancestor refs/heads/<base> HEAD`, merges or aborts, and returns `ok`/`merged`/`conflict`. It is used in `process_work`, `process_review` and `do_merge`. `send_back` stores `{tree, base}`.
- **`do_merge`:**
  - checks open descendants (`children`);
  - runs `ensure_base` (`conflict`);
  - runs the merge gate (`env`/`gate`);
  - then checks the main checkout: it must be on the base branch and clean, else `checkout`;
  - runs `git merge --no-ff --no-edit <branch>` **in the main checkout**;
  - closes the ticket and removes the worktree and branch.
- **`$BASE`** in prompts is `base_of(db)`. `commit_subject` and `specs.changed_since` also read the base.
- **Change tracking:** `specs.record_plan` stores `s["specs"][key] = {tickets, epic, commit, …}`. `sync_specs` creates the archive ticket when all tickets and descendants are closed, and `_finish` closes the epic once the archive ticket is closed. The archive kind uses `worktree` and `merge_or_hold` like a work ticket.
- **Approval:** `merge_or_hold` adds `ready-to-merge` when `require_approval` (default true), else merges. `cmd_approve` and `loop._merge_pending_ready` call `do_merge` for `ready-to-merge` tickets.

## Goals / Non-Goals

**Goals:**
- orch never writes to a working copy it does not own, except for the fast-forward of a clean checked-out target.
- With the key set, a change reaches the base branch as one merge, with one gate run and one approval.

**Non-Goals:**
- Risk-based approval (`xfl`).
- Automatic resolution of a base conflict on an integration branch.
- Integration branches across repos (multi-repo work packages).
- Pushing.

## Decisions

### 1. `merge_into(db, branch, target) -> (ok, kind, why)` with plumbing

Precondition: `ensure_base` against `target` returned `ok` or `merged`, so `target` is an ancestor of `branch`. Then:

1. `old = rev-parse refs/heads/<target>`. If it is not an ancestor of `branch`, return kind `conflict` ("target moved"), which goes through the base check again.
2. `tree = rev-parse <branch>^{tree}`. `new = git commit-tree <tree> -p <old> -p <branch> -m "Merge branch '<branch>' into <target>"`. Because `target` is an ancestor, the tree of a `--no-ff` merge equals the branch's tree, so no `merge-tree` is needed.
3. Find the worktrees that have `target` checked out (`git worktree list --porcelain`).
   - **None:** `git update-ref refs/heads/<target> <new> <old>`. The old value makes it a compare-and-swap.
   - **One, with no uncommitted tracked changes:** `git merge --ff-only <new>` in that worktree, which moves the ref and the files together. Then check that the ref is `new`.
   - **One, with uncommitted tracked changes:** kind `checkout`. That is a hold, as today.

All git calls are argument lists. Branch names come from orch's own naming (`branch_name`, `integration_branch`), never from agent output.

**Alternatives:**
- **An orch-owned integration worktree with `git merge`.** Git forbids checking out the same branch twice, so it fails while the human has the base branch checked out.
- **`merge-tree --write-tree`.** Not needed when the target is an ancestor, and that is always the case after `ensure_base`.

### 2. A ticket's base: `ticket_base(db, i, s) -> branch`

- It returns the integration branch when the repo has `integration_branches = true` and the ticket belongs to a recorded change. Membership is decided by the plan record's `tickets` or `root_of(tid) == rec["epic"]`; the archive ticket is below the epic.
- Otherwise it returns `base_of(db)`.

It replaces `base_of` in: `worktree` (start point), `ensure_base`/`sync_with_base` (merge source), `send_back` (base), `commit_subject`, `render` (`$BASE`) and `do_merge` (target). Planning code (`specs.on_base`, `changed_since`, `refresh_snapshot`) keeps `base_of`, because plans are made against the base branch.

### 3. Integration branch lifecycle

- **Name:** `integration_branch(rec) = f"{prefixes.get('feature','feature')}/{change name}"`. The name is checked against `git check-ref-format --branch`, and an invalid name holds the change with `needs-human`.
- **Creation:** in `worktree()`, when `ticket_base` is an integration branch that does not exist yet, `git branch <name> refs/heads/<base>`. orch never checks it out in the main checkout.
- **Following the base:** `sync_integration(db, rec)` runs before `worktree()` creates a ticket worktree and before `merge_into(..., integration)`.
  - It uses a temporary detached worktree under `.orch-worktrees/<db>/_change-<name>`.
  - If the base is not an ancestor, it runs `git merge --no-edit <base>`. If that is clean, the commit is published with `merge_into`-style CAS onto the integration ref.
  - On a conflict it aborts, sets `rec["conflict"] = paths` and `needs-human` on the epic, and holds dispatch and merges of the change's tickets (the loop checks `rec.get("conflict")`).
  - The hold clears when a human has merged the base into the integration branch, which is detected as base being an ancestor, and `needs-human` is removed from the epic.

### 4. Change merge: the epic as a merge unit

- `sync_specs`: in a repo with integration branches, when the archive ticket is closed (merged into the integration branch) and nothing else is open, it sets `rec["change_merge"] = "pending"` and calls `merge_or_hold` for the epic, with the integration branch as `st["branch"]` of the epic.
- `do_merge` handles an epic like a ticket:
  - `ensure_base` in a temporary worktree of the integration branch;
  - the full merge gate there;
  - `merge_into(db, integration, base)`.
- After success it deletes the integration branch (`git branch -D`), closes the epic ("Change merged into <base>") and marks the record done.
- `cmd_approve` and `_merge_pending_ready` already work on `ready-to-merge` ids, and the epic is one of them.
- A failed change merge gate holds the epic with `needs-human`. Every ticket was already gated on the integration branch, so a failure means a base interaction, which a human decides.

### 5. Gate reuse

The merge gate of a ticket into the integration branch records `gate_ok` as today, by tree. The change merge runs on the integration branch's tree, which differs from every ticket tree, so it is gated once.

### 6. `orch status`

A block "Changes:" lists each open integration branch with:
- the change and its epic;
- the open tickets;
- whether it waits for approval;
- whether it is held by a base conflict.

### 7. ADR-0019 "Integration branches and merges outside the checkout"

It records Decisions 1–6. It amends ADR-0012 Decision 4 (with integration branches the epic closes after the change merge), and records the security point: orch writes to working copies it does not own only as a fast-forward of a clean checked-out target.

## Risks / Trade-offs

- **[Risk]** `git merge --ff-only` in the human's clean checkout still changes files under an open editor. → Same as today's merge, but only when it is clean and on the target. Otherwise orch uses `update-ref`.
- **[Risk]** The human has the integration branch checked out somewhere. → It is treated like any checked-out target: fast-forward when clean, hold when not.
- **[Risk]** Long-lived integration branches drift from `develop`. → They are synced before every ticket and every merge. A conflict holds the change visibly.
- **[Trade-off]** With the key set, finished tickets reach `develop` later, because the whole change waits. Dependent changes (`bd dep` on an epic) start only after the change merge, which is already the rule.
- **[Risk]** The epic as a merge unit is new for approval tooling and statistics. → It is documented, and `orch status` shows it.

## Migration Plan

- Merges without a checkout apply to all repos on upgrade, with no config change.
- `integration_branches` defaults to `false`.
- A change that is already in progress when the key is turned on continues on the base branch: integration branches are only created for changes planned after the key is set (`rec["integration"] = True` at `record_plan`).
- Turning the key off while a change uses an integration branch keeps that change on its branch until its change merge.
