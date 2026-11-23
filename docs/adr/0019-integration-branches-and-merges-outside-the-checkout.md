# ADR-0019: Integration branches and merges outside the checkout

Status: Accepted · Date: 2026-10-15 · Amends ADR-0012 Decision 4 (with integration branches the epic closes after the change merge, not after the archive ticket) · Builds on ADR-0006 (merge holds without a counted attempt), ADR-0011 (merge gate), ADR-0012 (ticket hierarchy, `root_of`), ADR-0013 (gate reuse by tree), ADR-0018 (`ensure_base`, send-backs)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0026](0026-change-pipeline.md) (D7): security rule widened: release step moves release branch and tags; [ADR-0038](0038-integration-conflicts.md): out-of-scope item: agent resolves integration base conflict; [ADR-0125](0125-ports-tracker-vcs.md) (D1): single mover lives in adapters/git (GitVcs.merge_into); [ADR-0133](0133-merge-service.md) (D4): ticket merges run through the merge service (MergeSpec); [ADR-0137](0137-merge-service-changes.md) (D4): change merge runs through the merge service.

## Context

orch merges each ticket on its own, and it runs that merge in the human's working copy. Both of these cause more trouble the more orch does (`openspec/changes/change-integration/proposal.md`, "Why").

- **A change lands in pieces (`beads-orch-6ld`).** `gitops.worktree(db, i, st)` (gitops.py:65) starts every ticket branch from `base_of(db)`, and `do_merge` merges it back on its own. A change planned into 10–20 tickets reaches `develop` one ticket at a time, over hours, and `develop` holds a half-built feature in between. With `require_approval` the human approves every piece separately, each with a full merge gate, and never sees the feature as a whole. The pieces also collide: 6 of the 16 tickets of `4ie` and `79i` that were not first time right were sent back after merging `develop`, because their gate failed on code that another ticket of the same change had just merged (`docs/run-statistics.md`).
- **orch merges in the human's checkout (`beads-orch-27o`).** `gitops.do_merge(db, tid, s)` (gitops.py:514) checks for open descendants (`children`), runs `ensure_base` (`conflict`) and the merge gate (`env`/`gate`). Then it requires the repo's main checkout to be on the base branch with no uncommitted tracked changes (else `checkout`), and runs `git merge --no-ff --no-edit <branch>` **in that checkout**. On 2026-10-09, `782.27` was held because the main checkout was on another branch. When the checkout is on the base branch, merges land in the middle of the human's session. Before a multi-repo project starts, with people working in several checkouts, orch must stop touching them.

Today's code (snapshot 2026-10-15, after `sendback-integrity`):

- **Ticket branches.** `st["branch"]` is set only in `worktree()`, which runs `git worktree add -b <branch> <path> base_of(db)`.
- **Base checks.** `ensure_base(db, path)` (gitops.py:134) runs `merge-base --is-ancestor refs/heads/<base> HEAD`, then merges, or aborts on a conflict. It returns `("ok"|"merged"|"conflict", paths)` and is used by `process_work`, `process_review` and `do_merge`. `send_back` (gitops.py:588) stores `st["sent_back"] = {tree, base}` with `base` the head of `refs/heads/base_of(db)`.
- **Merge kinds.** `MERGE_HOLD_KINDS = {"env", "checkout", "children"}`. The other kinds send the ticket back.
- **Approval.** `merge_or_hold` (gitops.py:566) labels the ticket `ready-to-merge` when `require_approval` is set (the default), and otherwise calls `do_merge`. `cli.cmd_approve` (cli.py:312) and `loop._merge_pending_ready` (loop.py:289) call `do_merge` on `ready-to-merge` ids.
- **Other readers of the base.** `$BASE` in prompts is `base_of(db)` (agents.py:82). `commit_subject` (gitops.py:179) counts `base_of(db)..HEAD`. kinds.py:221, :310 and :413 read `base_of(db)`.
- **Planned changes.** `specs.record_plan` (specs.py:385) stores `s["specs"][key] = {tickets, epic, commit, format, tasks}`. `sync_specs` (specs.py:438) creates the archive ticket (role `spec-archive`, below the epic) once everything is closed. `_finish` (specs.py:420) closes the epic and sets `done` after the archive ticket is closed (ADR-0012 Decision 4). `archive.process_archive` uses `worktree` and `merge_or_hold`, like a work ticket.

This ADR records Decisions 1–7 of `openspec/changes/change-integration/design.md` (delta specs `merge-mechanics` and `change-integration` (new), `environment-failures` and `spec-planning` (modified)), its Risks and its Migration Plan. Where the design leaves a detail open, this ADR fixes it and says so ("Fixed here"). The threat model is updated by the security-architect ticket of the epic. This ADR names the trust boundaries it touches and their controls.

## Decision

### 1. `merge_into(db, branch, target)`: merges without a working copy

*Note (2026-11-05):* [ADR-0125](0125-ports-tracker-vcs.md) moves the single mover (`merge_into`, `_move_branch`) into `adapters/git.py` (`GitVcs`); what it does is unchanged.

```python
def merge_into(db: str, branch: str, target: str) -> tuple[bool, str, str]:
    """Merge refs/heads/<branch> into refs/heads/<target> without a working copy.
    (ok, kind, why); kind in {"", "conflict", "checkout", "env"}.
    Precondition: ensure_base against target returned "ok" or "merged"."""
```

Note the order: **`(ok, kind, why)`**, as in the design. `do_merge` keeps its own `(ok, why, kind)`.

Steps, all as git argument lists with `cwd=repo_path(db)`, and every branch passed as its full ref `refs/heads/<name>`, so no argument starts with `-`:

1. `old = git rev-parse --verify refs/heads/<target>^{commit}` and `head = git rev-parse --verify refs/heads/<branch>^{commit}`. **Fixed here:** if either fails, return `(False, "env", "Branch <name> not found in <db>.")`.
2. `git merge-base --is-ancestor <old> <head>`. Any non-zero exit returns `(False, "conflict", "target moved: <target> is at <old[:12]>, which <branch> does not contain")`.
3. `tree = git rev-parse <head>^{tree}`. Then `new = git commit-tree <tree> -p <old> -p <head> -m "Merge branch '<branch>' into <target>"`. Because `old` is an ancestor of `head`, the tree of a `--no-ff` merge is the branch's tree, so no `merge-tree` is needed. The author and committer come from the repo's git config, as with today's `git merge`. **Fixed here:** if `commit-tree` fails (for example, no identity is configured), return `(False, "env", "git commit-tree failed: <stderr[-300:]>")`.
4. `checkouts = checkouts_of(db, target)`. This parses `git worktree list --porcelain`: each block whose `branch` line is `refs/heads/<target>` gives its `worktree` path. Bare and detached entries are skipped. Then, through `_move_branch(db, target, new, old)`, which `sync_integration` shares (Decision 3):
   - **No checkout:** `git update-ref -m "orch: merge <branch>" refs/heads/<target> <new> <old>`. The third argument makes it a compare-and-swap. Any non-zero exit returns `(False, "conflict", "target moved: ...")`.
   - **One checkout:** `git status --porcelain --untracked-files=no` in it.
     - Non-empty output returns `(False, "checkout", "<path> has <target> checked out with uncommitted changes.")`. Nothing is written.
     - Empty output runs `git merge --ff-only <new>` in that checkout. **Fixed here:** if that exits non-zero (an untracked file would be overwritten, a commit came in between, the files changed after the status check), return `(False, "checkout", "Fast-forward of <path> to the merge failed: <stderr[-300:]>")`. After exit 0, `rev-parse refs/heads/<target>` must equal `new`; if it does not, return `(False, "conflict", "target moved: ...")`.
   - **More than one checkout** (only possible with `git worktree add --force`). **Fixed here:** return `(False, "checkout", "<target> is checked out in more than one working copy: <paths>.")`.
5. Return `(True, "", "")`.

Rules:

- **No force update.** No `-f`, no `update-ref` without the old value, no `reset`, and no `git merge` other than `--ff-only` in a clean checkout of the target.
- **Only orch's targets move.** `merge_into` is called only with `target == base_of(db)` or with an integration branch that orch created (`rec["integration_branch"]` of an open record of `db`; Decision 3). Both callers, `do_merge` and `sync_integration`, check this first with `movable(db, target, s) -> bool`. A target that is not movable is a programming error and raises `ValueError`.
- **Branch names come only from orch's own naming.** That is `st["branch"]` from `branch_name(i)` and the integration name from `integration_branch(k)`, never from agent output.
- **No retry inside `merge_into`.** A failed compare-and-swap means "target moved". **Fixed here (what "goes through the base check again" means):**
  - On `"conflict"` from `merge_into`, `do_merge` goes back to its `ensure_base` step **once**. That step merges the new target into the branch and gates again; gate reuse by tree (ADR-0013) avoids a rerun only when the tree is unchanged.
  - If the target moves again, `do_merge` returns kind `"moved"`. This new kind does not send the ticket back and does not hold it (Decision 4, `MERGE_WAIT_KINDS`).
  - A real merge conflict found in that second `ensure_base` is the existing `"conflict"` send-back.

Today's checks "main checkout on another branch" and "main checkout has uncommitted changes" in `do_merge` are removed, and so is the `git merge` / `git merge --abort` in `repo_path(db)`. The main checkout now matters only when it has the target checked out. Kind `"merge"` no longer occurs.

### 2. A ticket's base: `ticket_base(db, i, s)`

```python
def change_of(db: str, tid: str, s: dict) -> tuple[str, dict] | None:
    """The open integration record (key, rec) that tid belongs to, else None."""


def ticket_base(db: str, i: dict, s: dict) -> str:
    """rec["integration_branch"] (or the name it will get) for a ticket of an integration
    change, else base_of(db)."""
```

- **`change_of`** walks `s.get("specs") or {}` in sorted key order and returns the first record that meets all of these:
  - its key starts with `f"{db}:"`;
  - it has `rec.get("integration") is True`;
  - it has neither `done` nor `blocked` set (Decision 3);
  - the ticket is a member: `tid in rec.get("tickets", {})`, or `root_of(tid) == rec.get("epic")` (this covers the archive ticket, replan sub-tickets and late children).

  The epic itself is not a member: its merge target is the base branch (Decision 4).
- **`ticket_base`** returns `rec.get("integration_branch") or integration_branch(k)` for a member, and otherwise `base_of(db)`.
- **Fixed here (the key versus the Migration Plan):** the design states the condition as "the repo has `integration_branches = true` and the ticket belongs to a recorded change". The Migration Plan also says that turning the key off keeps a running change on its branch. So `ticket_base` reads only `rec["integration"]`, and never the key. The key decides only at `record_plan` (Decision 3). For new changes the two conditions are the same.

`ticket_base` replaces `base_of` in the following places. Where a function takes only `(db, path)`, it gets a keyword-only `base: str | None = None` (`None` means `base_of(db)`, so existing callers and tests keep working):

| Site | Today | With this ADR |
|---|---|---|
| `gitops.worktree` start point (gitops.py:75) | `base_of(db)` | `worktree(db, i, st, base=None)`; callers pass `ticket_base` |
| `gitops.sync_with_base` merge source (gitops.py:88) | `base_of(db)` | `sync_with_base(db, path, *, base=None, leave_conflict=False)` |
| `gitops.ensure_base` (gitops.py:136) | `refs/heads/base_of(db)` | `ensure_base(db, path, *, base=None)` |
| `gitops.send_back` stored base (gitops.py:604) | `refs/heads/base_of(db)` | `refs/heads/ticket_base(db, i, s)` |
| `kinds.process_work` finding and "no change" check (kinds.py:221, :310) | `base_of(db)` | `ticket_base(db, i, s)`, computed once per run |
| `kinds.process_review` conflict text and `ensure_base` (kinds.py:413) | `base_of(db)` | `ticket_base(db, impl, s)` |
| `gitops.commit_subject` (gitops.py:181) | `base_of(db)..HEAD` | `commit_subject(db, path, i, st, reason=None, *, base=None)` |
| `agents.render` `$BASE` (agents.py:82) | `base_of(db)` | the default stays; the work and review call sites (kinds.py:239, :430) pass `BASE=ticket_base(...)` in `kw`, which overrides it |
| `gitops.do_merge` target (gitops.py:525) | `base_of(db)` | `ticket_base(db, i, s)` for a ticket; `base_of(db)` for a change epic (Decision 4) |
| `cli.cmd_approve` success line (cli.py:325) | `base_of(db)` | the target computed before `do_merge` |

These keep `base_of`, because plans are made against the base branch: `specs.format_on_base`, `specs.on_base`, `specs.title_of`, `specs.base_commit`, `specs.changed_since` and `gitops.refresh_snapshot`.

**Approval.** A ticket merge into an integration branch runs the full merge gate (`run_gate(..., merge=True)`) and skips approval. `merge_or_hold` calls `do_merge` directly when `ticket_base(db, i, s) != base_of(db)`, whatever `require_approval` says.

### 3. Integration branch lifecycle

**Key and record.** Per repo, `[repos.<db>] integration_branches` is a bool, default `false`. A non-bool raises `ConfigError("orch.toml: [repos.<db>] integration_branches must be a boolean, got <v!r>")`: exit 2 at load, and a reload keeps the previous config. `config.integration_branches(db) -> bool` reads it.

`specs.record_plan` sets `rec["integration"] = True` only while the key is on, and only for a record that is **new**: no record existed for the key, or the existing record had `done` (a revised, finished folder). For a new record with the key off, `integration` is removed. An existing open record keeps its value. So a change already in progress when the key is turned on stays on the base branch, and a change on an integration branch stays there when the key is turned off.

**Name.**

```python
def integration_branch(k: str) -> str:
    """f"{prefix}/{PurePosixPath(path).name}" for the record key k = "<db>:<path>";
    prefix = C.general.get("branch_prefixes", {}).get("feature", "feature")."""
```

The design writes `integration_branch(rec)`. **Fixed here:** the folder name lives in the record key, not in the record, so the key is the argument.

**Creation: `ensure_integration(db, k, rec) -> bool`**, called from `ticket_worktree` (below) before the first worktree of a change is created:

1. If `rec.get("integration_branch")` is set and `refs/heads/<it>` exists, return `True`.
2. Check the name:
   - it must not start with `-`;
   - `git check-ref-format --branch <name>` must exit 0;
   - unless the record already names this branch (a crash between steps 3 and 4), `refs/heads/<name>` must not exist yet, because orch moves only branches it created.

   If a check fails, set `rec["blocked"] = why` and call `needs_human(db, rec["epic"], why)` with one of these texts:
   - `change folder name <name!r> gives no valid branch name (<candidate>)`
   - `branch <name> exists and was not created by orch; delete or rename it`

   Both are followed by `. Remove needs-human from <epic> to continue.` Then return `False`.
3. Set `rec["integration_branch"] = name`, before the git call, so a crash after `git branch` leaves a branch the record names.
4. Run `git branch <name> refs/heads/<base>`, where `<name>` is a short name that passed `check-ref-format --branch`. orch never checks it out in the main checkout. A non-zero exit removes `rec["integration_branch"]`, logs the error and returns `False`; the ticket waits for the next pass.

**Releasing `blocked`.** **Fixed here:** `check_changes(s)` (below) sees that the epic no longer has `needs-human`. It removes `blocked` and checks the name again.
- If the name is usable now, the change continues on its integration branch.
- Otherwise it removes `rec["integration"]` and logs `<k>: no integration branch; the change uses <base>`.

Nothing of the change can be on the integration branch yet, because `blocked` is set only before creation, so falling back is safe.

**Ticket worktrees: `ticket_worktree(db, i, s) -> tuple[Path, str] | None`.** This is the one entry point for ticket worktrees in `process_work` and `archive.process_archive`. It replaces their `worktree(db, i, st)` call and runs **before** `set_status(..., "in_progress")`.
- For a member ticket whose worktree path does not exist yet, it runs `ensure_integration`, then `sync_integration`.
- It returns `None` (no attempt is counted, and the ticket stays open) when:
  - the change is `blocked`;
  - the change has a `conflict`;
  - `ensure_integration` returned `False`;
  - `sync_integration` returned `"conflict"` or `"retry"`.
- Otherwise it returns `worktree(db, i, st, base=ticket_base(db, i, s))`.

`process_review` and `do_merge` keep `worktree(..., base=ticket_base(...))`, because the branch already exists.

**Following the base: `sync_integration(db, k, rec) -> tuple[str, list[str]]`.** It returns `"ok"`, `"merged"`, `"conflict"` or `"retry"`, plus the conflicting paths. It runs before `ticket_worktree` creates a worktree, before a ticket merge into the integration branch, and before a change merge (Decision 4).

1. `base, name = base_of(db), rec["integration_branch"]`. If `git merge-base --is-ancestor refs/heads/<base> refs/heads/<name>` exits 0:
   - if `rec.get("conflict")` is set, remove it, remove `needs-human` from the epic, and log `<k>: base conflict resolved`;
   - return `("ok", [])`.
2. Take `old = rev-parse refs/heads/<name>`. Create a temporary detached worktree: `p = C.wt_root / db / ("_change-" + name.replace("/", "-"))`, after `git worktree remove --force <p>` and `git worktree prune` if a leftover exists, then `git worktree add --detach <p> refs/heads/<name>`.
3. Run `git merge --no-edit -m "Merge branch '<base>' into <name>" refs/heads/<base>` in `p`.
   - **Exit 0:** `new = rev-parse HEAD`, then `_move_branch(db, name, new, old)`.
     - Success returns `("merged", [])`.
     - A failed compare-and-swap (the human committed to the integration branch in between) or a dirty checkout of `<name>` returns `("retry", [])`. Nothing is labelled, and the next pass tries again. **Fixed here.**
   - **Non-zero:** `paths = unmerged_paths(p)`, then `git merge --abort`. If `rec.get("conflict") != paths`, set `rec["conflict"] = paths` and call `needs_human(db, rec["epic"], f"Merging {base} into {name} conflicts in: {paths_text(paths)}. Merge it into {name} by hand; orch continues when {name} contains {base}.")`. The integration branch is unchanged. Return `("conflict", paths)`.
4. Always remove `p` (`git worktree remove --force`, in a `finally`).

**The hold.** While `rec.get("conflict")` or `rec.get("blocked")` is set:
- `loop.next_ticket` skips every member ticket. It checks `change_of` only after the existing status, label and role checks, and logs `<tid>: held by change <k>` once per hold, like `_HELD`.
- `do_merge` of a member returns the wait kind `"change"` (Decision 4).

**`check_changes(s) -> None`.** It runs once per loop pass after `specs.sync_specs`. For each open integration record:
- with `conflict`: it checks `--is-ancestor` as in step 1, without merging, and clears the hold when the human has merged the base into the integration branch;
- with `blocked`: it applies the release rule above.

### 4. The change merge: the epic as merge unit

**Trigger (`specs.sync_specs`).** For an open record with `rec.get("integration_branch")`, the point where `_finish` runs today becomes the change merge:
- OpenSpec: the archive ticket is closed (that is, merged into the integration branch), and `_late_children` is empty;
- Spec Kit: every recorded ticket is closed and `_late_children` is empty. **Fixed here:** a Spec Kit feature has no archive ticket.

`sync_specs` then:
1. if `rec.get("change_merge")` is already `"pending"`, does nothing (the merge waits for approval or a human); if it is `"merged"`, calls `_finish` (see the error paths);
2. otherwise sets `rec["change_merge"] = "pending"`, sets `tstate(s, repo, epic)["branch"] = rec["integration_branch"]`, and calls `gitops.merge_or_hold(repo, issue(repo, epic), s)`.

A record with `integration` but no `integration_branch` (no ticket ever needed a worktree) finishes with `_finish` as today. This adds the import edge `specs → gitops`. `gitops` does not import `specs`, so the direction `gitops ← specs ← kinds` holds.

**`merge_or_hold` for the epic** follows `require_approval`:
- `true`: the epic gets `ready-to-merge`, plus the notification `<epic> (<db>): change <name> ready → orch approve <epic>`;
- `false`: it calls `do_merge`.

`cmd_approve` and `_merge_pending_ready` already work on `ready-to-merge` ids, so the epic is merged by `orch approve <epic>` or automatically.

**`do_merge(db, tid, s)` for a change epic** (`change_epic(db, tid, s) -> tuple[str, dict] | None`: the open record with `rec["epic"] == tid` and `rec.get("change_merge") == "pending"`). This branch runs **instead of** the ticket path, and it never calls `worktree()` or `remove_worktree()`:

1. Open descendants → `"children"`, as for tickets.
2. `sync_integration(db, k, rec)`. This is the design's "`ensure_base` in a temporary worktree of the integration branch": it makes the integration branch contain the base and publishes that by compare-and-swap.
   - `"conflict"` → `(False, why, "change")`; the epic already has `needs-human`;
   - `"retry"` → `(False, why, "moved")`.
3. Create the temporary detached worktree `p` of step 2 of `sync_integration` at `refs/heads/<name>`, and keep `head = rev-parse HEAD`. Run `run_gate(db, epic_issue, p, merge=True, st=tstate(s, db, tid))`. That is the full `test_command`, with gate reuse by tree (Decision 5).
   - A failed gate → `(False, f"After merging {base}: {why}", "gate")`, or `"env"` for an environment fault.
4. If `rev-parse refs/heads/<name>` is no longer `head` → `(False, "...", "moved")`. Otherwise run `merge_into(db, name, base)`; on `"conflict"`, go back to step 2 once, then return `"moved"`, as in Decision 1.
5. Remove `p` (in a `finally`).
6. On success:
   - set `rec["change_merge"] = "merged"` first, so nothing merges the change twice;
   - `git branch -D <name>`, only after `merge_into` succeeded and only for `rec["integration_branch"]`;
   - remove `ready-to-merge` and `needs-human` from the epic;
   - `bd_close(db, tid, f"Change merged into {base}")`, then set `rec["done"] = True`;
   - log `<tid>: change <name> merged into <db>/<base>`;
   - `emit("merged", db=db, ticket=epic_issue, branch=name)`, the existing event with its existing kwargs.

**`do_merge` for a member ticket** keeps today's order and adds two steps:
- `sync_integration` comes first, after the children check: `"conflict"` → kind `"change"`, `"retry"` → kind `"moved"`;
- the merge itself is `merge_into(db, branch, ticket_base(...))`.

On success it closes the ticket with `Merged into <integration branch>` and removes its worktree and branch, as today.

**Failure routing: one helper `route_merge_failure(db, i, s, why, kind) -> str`.** **Fixed here:** `merge_or_hold`, `cmd_approve` and `_merge_pending_ready` call it instead of their three copies of `if kind in MERGE_HOLD_KINDS: hold_after_env_fault(...) else: reopen_after_merge_failure(...)`. It returns `"held"`, `"waiting"` or `"sent back"`, so `cmd_approve` can print the matching line.

- `MERGE_WAIT_KINDS = frozenset({"moved", "change"})`: the ticket or epic keeps (or gets) `ready-to-merge` with no `needs-human` and no notification, and orch logs `<tid>: merge waits (<kind>) — <why[:300]>`.
  - The loop retries in `_merge_pending_ready`. That function now also handles `ready-to-merge` member tickets in repos with `require_approval = true`, because their merge needs no approval. It still skips ids with `needs-human` and members of a held change.
  - `cmd_approve` prints `<tid>: merge waits (<kind>): <why>. Run orch approve <tid> again.`
- A change epic: every other kind goes to `hold_after_env_fault`. The epic keeps `ready-to-merge` and gets `needs-human` with the gate's finding (it names the failing tests, ADR-0018 Decision 7). Nothing is sent back: every ticket was already gated on the integration branch, so a failed change merge gate is a base interaction, and a human decides.
- A ticket: `MERGE_HOLD_KINDS` holds and the rest sends it back, as today.

### 5. Gate reuse (unchanged)

The merge gate of a ticket into the integration branch records `gate_ok` by tree, as today (ADR-0013 Decision 2). The change merge gates the integration branch's tree. That tree differs from every ticket tree, so it is gated once, and the epic's own `tstate` holds its result. If an approval is repeated on an unchanged integration tree with the same fingerprint, the gate is reused by the existing rule.

### 6. `orch status`: "Changes:" block

`cmd_status` prints the block `Changes:` after the existing blocks, with one line per open record that has `integration_branch`, sorted by key. If no such record exists, the block is left out. Format:

```
Changes:
  feature/x  change x (epic beads-orch-abc): 3 open tickets
  feature/y  change y (epic beads-orch-def): waiting for approval → orch approve beads-orch-def
  feature/z  change z (epic beads-orch-ghi): held — base conflict in a.py, b.py
```

- **Open tickets:** the open descendants of the epic.
- **Waiting for approval:** `change_merge == "pending"` and the epic has `ready-to-merge` without `needs-human`.
- **Held:** `conflict` (`held — base conflict in <paths_text>`), `blocked` (`held — <blocked>`), or `needs-human` on a pending epic (`held — needs human`).

The parts are joined with `; `. A blocked record without a branch is shown with the name it would get.

### 7. This ADR and its amendment

This ADR records Decisions 1–6. It amends **ADR-0012 Decision 4**: in a repo with integration branches, a change's epic is closed and the folder marked `done` after the change merge into the base branch, not after the archive ticket is closed. Without integration branches, ADR-0012 Decision 4 holds unchanged. ADR-0012 carries a one-line amendment note pointing here.

It also records the security rule, which replaces the AGENTS.md non-negotiable "never commits to a base branch except the `--no-ff` merge in `gitops.do_merge`":

> orch moves a base branch or an integration branch only by the merge commit of `gitops.merge_into` (compare-and-swap ref update, or a fast-forward of a clean checkout that has the target), and never runs `git merge` in a checkout it does not own.

The `git merge` that `sync_integration` runs to bring the base into an integration branch runs in orch's own temporary worktree, and its result is published by the same compare-and-swap.

## Rejected alternatives

- **An orch-owned integration worktree with `git merge`.** Git refuses to check out the same branch in a second worktree, so this fails whenever the human has the base branch checked out, which is the normal case. Forcing it (`--force`) would let two working copies disagree about one branch.
- **`git merge-tree --write-tree`.** It computes a three-way merge without a working copy, but it is not needed: after `ensure_base` the target is always an ancestor of the branch, so the merged tree is the branch's tree. It would also need git ≥ 2.38 and its own conflict output parsing.
- **Keeping today's merge in the main checkout.** That is the `27o` failure: a main checkout on another branch holds every merge, and merges on the base branch change files under the human's open session.
- **A rebase or squash onto the base.** Ticket commits carry trailers and their history is the review record. A `--no-ff` merge commit per ticket and per change keeps both, as today.
- **Integration branches always on.** That would change what `develop` receives and when approvals are asked for every workspace on upgrade. The key is opt-in per repo, so every workspace keeps its current flow until it decides.

## Consequences and risks

From design "Risks / Trade-offs":

- **Risk: `git merge --ff-only` in the human's clean checkout still changes files under an open editor.** This is the same as today's merge, but now it happens only when that checkout is clean and on the target. In every other case orch uses `update-ref` and leaves the files alone. The fast-forward also runs the checkout's `post-merge` hook, as today's merge does.
- **Risk: the human has the integration branch checked out somewhere.** It is treated like any checked-out target: a fast-forward when it is clean, and a wait (`"retry"`, ticket kind `"moved"`) or a hold (`"checkout"`) when it is not.
- **Risk: long-lived integration branches drift from `develop`.** They are synced before every ticket worktree, every ticket merge and the change merge, and on every loop pass for each open integration branch that lacks the base (amendment beads-orch-t0ato). A conflict holds the change visibly (`needs-human` on the epic, the `orch status` "Changes:" block).
- **Trade-off: with the key set, finished tickets reach `develop` later, because the whole change waits.** Dependent changes (`bd dep` on an epic) start only after the change merge, which is already the rule: the epic is open until then.
- **Risk: the epic as merge unit is new for approval tooling and statistics.** `orch approve` lists it, `orch status` shows it, and `merged` is emitted with the epic as `ticket`. `docs/architecture.md` and `docs/extending.md` document it. Plugins that assume `merged` always names a work ticket must check `issue_type`.

Fixed here:

- **Narrow race: the human checks out the target between `git worktree list` and `update-ref`.** The ref moves under that checkout, and the merge's changes then appear reverted in its index. The window is a few milliseconds. orch does not lock the human's checkout, and the state is recoverable with `git reset --keep`. This is accepted and documented in `docs/architecture.md`.
- **Behaviour change (environment-failures):** a main checkout on another branch no longer holds merges. Uncommitted tracked changes hold a merge only when that working copy has the target checked out.
- **Trust boundaries and controls (for the security-architect ticket):**
  - *`refs/heads/<base>` and integration refs*: they move only through `_move_branch`. That is either `update-ref` with the old value (compare-and-swap) or `--ff-only` in a clean checkout; never a force or a reset. The target must be `movable` (the base branch, or a branch orch created and recorded), and `git branch -D` runs only on the recorded integration branch after its change merge.
  - *The human's checkouts*: orch reads them (`worktree list`, `status`) and writes to them only by the clean fast-forward. It never runs `git merge` in a checkout it does not own. The base merge into an integration branch happens in an orch-owned temporary detached worktree.
  - *Branch names derived from change folder names*: the folder's last path component is human-written. It is checked with `git check-ref-format --branch` and a leading `-` is rejected; refs are passed fully qualified in argument lists (no `shell=True`). An existing branch that orch did not create is never adopted. One narrow recovery exception (beads-orch-mf3l): when the record has lost `integration_branch` (a state merge dropped it), the exact derived name is adopted if its tip is an ancestor of the configured base branch (no commit of its own); a branch with any commit outside the base is still held.
  - *Agent output*: unchanged. No new result-file field is read, and merge messages are built only from orch's names.
- **New contract surfaces (additive):**
  - the per-repo key `integration_branches`;
  - the record fields `integration`, `integration_branch`, `conflict`, `blocked` and `change_merge` in `s["specs"]`, which older versions ignore;
  - the `ready-to-merge` label on epics;
  - the epic close text `Change merged into <base>`;
  - the `orch status` block;
  - the log lines of Decisions 3 and 4.

  No result-file field, hook event, prompt placeholder or kind is added. `$BASE` keeps its name and now means the ticket's base.
- **Hooks:** no new event. The `merged` event keeps its kwargs and goes through `hooks.emit`, so a plugin hook still cannot stop the loop.
- **No new dependency** (ADR-0004): git plumbing through `util.git`, plus `pathlib`.
- **Out of scope** (proposal): risk-based approval rules (`beads-orch-xfl`); a ticket that resolves a base conflict on the integration branch (for now a human resolves it) — amended by ADR-0038, which adds the opt-in `integration_conflict_role` for it; integration branches for delegated multi-repo work packages; pushing.

## Implementation guidance

Work packages map to `openspec/changes/change-integration/tasks.md`.
- **`security-sensitive`:** packages 2.1, 2.2, 3.1, 3.2, 3.3 and 4.1. They change git operations, derive branch names from folder names, or touch the merge gate.
- **Not security-sensitive:** 4.2 (status output).
- **Docs-only:** 5.1 (docs and templates) and 1.1 (this ADR).

Loop behaviour is proved end to end with the fakes in `tests/test_flow.py` and the new `tests/test_flow_change_integration.py`, not by mocking internals.

**Touch points:**

| File | Change |
|---|---|
| `src/beads_orch/gitops.py` | `merge_into`, `_move_branch`, `checkouts_of`, `movable`; `change_of`, `change_epic`, `ticket_base`, `integration_branch`, `ensure_integration`, `sync_integration`, `ticket_worktree`, `check_changes`; `base=` keyword on `worktree`, `sync_with_base`, `ensure_base` and `commit_subject`; `send_back` stores the ticket base; `do_merge` uses `merge_into` and gains the epic branch; `MERGE_WAIT_KINDS`, `route_merge_failure`; `merge_or_hold` skips approval for members; the main-checkout checks and the `git merge` in `repo_path(db)` are removed |
| `src/beads_orch/kinds.py` | `process_work`: `ticket_worktree` before `set_status`, `None` → return; `ticket_base` for the finding text, the "no change after send-back" check and `$BASE`; `process_review`: `ensure_base(..., base=...)`, conflict text, `$BASE` |
| `src/beads_orch/archive.py` | `process_archive`: `ticket_worktree` instead of `worktree`; `merge_or_hold` unchanged (a member skips approval) |
| `src/beads_orch/loop.py` | `next_ticket` skips members of a held change; `_merge_pending_ready` also merges `ready-to-merge` members in approval repos and uses `route_merge_failure`; `gitops.check_changes(s)` after `specs.sync_specs(s)` |
| `src/beads_orch/specs.py` | `record_plan` sets or removes `integration` for new records only; `sync_specs` starts the change merge (Decision 4) instead of `_finish` for records with `integration_branch`; new import of `gitops.merge_or_hold` and `state.tstate` |
| `src/beads_orch/agents.py` | none in `render` (the `BASE` default stays `base_of(db)`; callers override it through `kw`) |
| `src/beads_orch/cli.py` | `cmd_approve` uses `route_merge_failure` and prints the real target; `cmd_status` "Changes:" block |
| `src/beads_orch/config.py` | `_check_gate_keys` (or a new `_check_repo_keys` in its loop) validates `integration_branches`; `integration_branches(db) -> bool` |
| `src/beads_orch/templates/orch.toml`, `orch-workspace.toml` | a commented line under each repo's `require_approval`: `# integration_branches = false   # true: one feature/<change> branch per planned change, one change merge` |
| `src/beads_orch/prompts/*.md` | none (`$BASE` keeps its name; first lines and spec headings unchanged) |
| `tests/fakes/agent` | none. **Fixed here:** no new marker is needed, because the flow tests create base conflicts by committing to the base branch from the test |
| `docs/extending.md` | `integration_branches` in the repo key table with its compatibility note; `merged` may name an epic; `$BASE` is the ticket's base |
| `docs/architecture.md` | a ticket's life (base = `ticket_base`, integration sync), merging (`merge_into`, compare-and-swap, the clean fast-forward, the change merge), failure handling (`MERGE_WAIT_KINDS`, the epic hold), the state table (the record fields), the security model (no writes to the human's checkout except a clean fast-forward), the dependency line (`specs → gitops`) |

**Signatures:**

```python
# gitops.py
MERGE_HOLD_KINDS = frozenset({"env", "checkout", "children"})
MERGE_WAIT_KINDS = frozenset({"moved", "change"})


def merge_into(db: str, branch: str, target: str) -> tuple[bool, str, str]: ...  # (ok, kind, why)
def _move_branch(db: str, target: str, new: str, old: str) -> tuple[bool, str, str]: ...
def checkouts_of(db: str, target: str) -> list[Path]: ...
def movable(db: str, target: str, s: dict) -> bool: ...
def change_of(db: str, tid: str, s: dict) -> tuple[str, dict] | None: ...
def change_epic(db: str, tid: str, s: dict) -> tuple[str, dict] | None: ...
def ticket_base(db: str, i: dict, s: dict) -> str: ...
def integration_branch(k: str) -> str: ...
def ensure_integration(db: str, k: str, rec: dict) -> bool: ...
def sync_integration(
    db: str, k: str, rec: dict
) -> tuple[str, list[str]]: ...  # ok|merged|conflict|retry
def ticket_worktree(db: str, i: dict, s: dict) -> tuple[Path, str] | None: ...
def check_changes(s: dict) -> None: ...
def worktree(db: str, i: dict, st: dict, base: str | None = None) -> tuple[Path, str]: ...
def sync_with_base(
    db: str, path, *, base: str | None = None, leave_conflict: bool = False
) -> bool | str: ...
def ensure_base(db: str, path, *, base: str | None = None) -> tuple[str, list[str]]: ...
def commit_subject(db, path, i, st, reason=None, *, base: str | None = None) -> str: ...
def do_merge(
    db: str, tid: str, s: dict
) -> tuple[bool, str, str]: ...  # (ok, why, kind), unchanged order
def route_merge_failure(
    db: str, i: dict, s: dict, why: str, kind: str
) -> str: ...  # held|waiting|sent back


# config.py
def integration_branches(db: str) -> bool: ...
```

**Proving tests** (each ticket names its own):

- `tests/test_merge_into.py` (new, unit, temporary git repos), one test per merge-mechanics scenario:
  - main checkout on another branch with uncommitted changes: the target gains a merge commit with parents `(old, head)`, the branch's tree and the message `Merge branch '<branch>' into <target>`, and the main checkout's `HEAD`, index and files are byte-identical;
  - main checkout on the target and clean: fast-forwarded, the files match;
  - main checkout on the target with a tracked change: `("checkout", ...)`, the ref and files unchanged;
  - a commit to the target between `rev-parse` and `update-ref` (monkeypatched `util.git` hook point): `("conflict", "target moved: ...")`, the human's commit kept;
  - a target that is not an ancestor: `"conflict"` with no commit created;
  - a missing branch: `"env"`;
  - a recorded `util.git` call list contains `update-ref`/`merge --ff-only` only for `refs/heads/<base>` or the recorded integration branch, and never `-f` or `reset`;
  - `movable` is false for any other branch, and `merge_into` raises `ValueError` through `do_merge`.
- `tests/test_gitops.py`: `checkouts_of` parses porcelain output with bare, detached and locked entries; `integration_branch` uses the prefix and the folder name; `ensure_integration` blocks an invalid name (`"a b"`, `"x.lock"`, `"-x"`) and a foreign existing branch, and adopts a recorded one; `sync_integration` returns `ok`, `merged`, `conflict` (integration ref unchanged, temp worktree gone) and `retry`.
- `tests/test_config.py`: `integration_branches = "yes"` and `= 1` exit 2 naming the key; a missing key is `False`.
- `tests/test_specs.py`: `record_plan` sets `integration` for a new record with the key on, not for an existing open record, and removes it for a new record with the key off; `change_of` and `ticket_base` for a recorded ticket, an epic descendant, the epic itself, a ticket without a change, a `done` and a `blocked` record.
- `tests/test_flow.py` (updated, package 2.2): the existing environment-failure flow tests that set up the main checkout. "Main checkout on another branch" now merges, and "Target checked out with changes" holds with `needs-human`, role and findings unchanged.
- `tests/test_flow_change_integration.py` (new, fakes, `require_approval = true`, `integration_branches = true`):
  - the first ticket creates `feature/<name>` at the base head, and its branch starts from it;
  - `$BASE` in the rendered worker prompt is `feature/<name>`;
  - a reviewed ticket merges into `feature/<name>` without `orch approve`, and `develop` is unchanged;
  - a commit on `develop` reaches `feature/<name>` before the next ticket's worktree;
  - a conflicting commit on `develop` holds dispatch and merges, sets `needs-human` on the epic with the paths, leaves `feature/<name>` unchanged, and clears after a manual merge;
  - a planned change with two tickets and its archive ticket ends with one `orch approve <epic>`, one merge commit on `develop` whose second parent is `feature/<name>`, the branch deleted and the epic closed only then;
  - a failing change merge gate keeps `ready-to-merge`, adds `needs-human` and sends nothing back;
  - a ticket without a change merges into `develop` as before;
  - turning the key off mid-change keeps the change on its branch.
- `tests/test_status_changes.py` (new): the "Changes:" block for a change with open tickets, a change waiting for approval and a held change; no block without integration records.

**Error paths:**
- a non-zero exit of `git worktree list` returns `"env"`, and is never read as "no checkout";
- a failing `git worktree remove` of a temporary worktree is logged and left for the next `prune`;
- `git branch -D` failing after a successful change merge is logged (`could not delete <name>`), and the epic still closes;
- `bd_close` of the epic failing after the change merge is logged and leaves `done` unset. `rec["change_merge"] = "merged"` stops a second merge, and the next `sync_specs` pass calls `_finish(repo, k, rec, f"Change merged into {base}")` for a record with `change_merge == "merged"` that is not `done`;
- a `needs_human` notification failing is logged, as today.

**Changelog** (by the implementation, package 5.1): `changelog.d/+change-integration.added.md` (the `integration_branches` key, the change merge, the status block) and `changelog.d/+merge-mechanics.changed.md` (merges no longer use the main checkout; a main checkout on another branch no longer holds merges).

## Migration

1. **All repos, on upgrade, no config change:** merges are built without a working copy. A main checkout on another branch no longer holds merges (environment-failures). A main checkout on the base branch is fast-forwarded when clean and holds the merge when it has tracked changes, as today.
2. **`integration_branches` defaults to `false`.** Without the key, every ticket starts from and merges into the base branch as before.
3. **A change in progress when the key is turned on continues on the base branch.** Only records created by a plan after the key is set get `rec["integration"] = True`. A finished folder planned again counts as new.
4. **Turning the key off while a change uses an integration branch** keeps that change on its branch until its change merge, because `ticket_base` reads the record, not the key.
5. **Not BREAKING** for `orch.toml` or result files: one optional key is added and nothing is removed. The behaviour change of step 1 ships as a `changed` fragment.
6. **This workspace:** after the release, the human sets `integration_branches = true` for `beads-orch` in this repo's `orch.toml` (a human follow-up from tasks.md). The first change planned after that runs on `feature/<change>`.
7. **Plugins:** a `merged` handler may now receive an epic. Handlers that only expect work tickets check `issue_type`.
8. **Rollback:** reinstall the previous version. It ignores the new record fields. An open integration branch stays as a normal branch, and its merged tickets are closed, so the human merges it by hand (`git merge --no-ff feature/<change>` on the base branch) and closes the epic.

## Amendment (beads-orch-19lt): the mover enforces which branches may move

`_move_branch` and `merge_into` take a required keyword `allowed(branch) -> bool` and refuse any other target with kind `refused`; the signatures above gain `*, allowed`. Callers pass `movable`, `release_movable`, the integration record or exactly one release branch. The release steps no longer run `update-ref`: the release worktree has a detached HEAD, and a validated release commit or merge back is published through `_move_branch` under the branch lock, so a rejected result never moves the branch.

## Amendment (beads-orch-t0ato): every open integration branch follows the base

The base branch moves only when something merges into it (a change merge, a standalone ticket merge, the release merge-back). That move reaches every open integration branch of the repo, not only the branch of the change that had the event. On every loop pass, each open change whose branch lacks the base head is synced with the same rules as before; a conflict takes the ADR-0038 path, so it surfaces when the base moves. A branch with a running merge is skipped and retried on a later pass.

On every pass, the clean worktrees of idle members are reconciled with the integration branch, even when another path already synced the branch. A failed update is retried on later passes. A running member gets the branch at its next dispatch. A dirty worktree is never touched and is logged once per worktree and reason. Each sync is logged once per change: `<change>: synced <base> <sha>`.
