# Design

## Context

See proposal.md (Why). The relevant current code:

- **`gitops.sync_with_base(db, path)`** (gitops.py:83): does nothing on a dirty worktree. Otherwise `git merge --no-edit <base>`, and on a conflict `git merge --abort` and `False`. It is called at the start of `process_work` (kinds.py:212), where the result is only a finding text, and in `do_merge` before the merge gate (gitops.py:434, kind `conflict`).
- **`reopen_after_merge_failure`** (gitops.py:484): removes `ready-to-merge`, moves `impl-*` to `impl-complex`, overwrites `st["findings"]` and reopens. No counter and no history entry.
- **Ticket state** (`state.tstate`): `attempts`, `review_rounds`, `replans`, `history`, `findings`, `branch`, `gate_ok`, `last_gate`, `session`. `escalate` resets `attempts` and `review_rounds`, and a replan resets them too while counting `replans`.
- **Gate:** `_gate_once` returns `(None, "", False)` on `TimeoutExpired`, so no output survives. `_execute_gate` keeps `out[-2500:]` on failure and `out[-2000:]` as the flaky tail. `_record_flaky` logs `gate flaky — failed, passed on rerun (<cmd>)` and emits `gate_flaky(db, ticket, command, output)`. `beads.flaky_note` appends to "Flaky tests in the <db> gate".
- **Reviews:** created in `process_work` after gate and commit. `process_review` runs the reviewer and never checks the base.
- **Commit:** `commit_all` is `git add -A` plus `git commit` when something is staged. With `MERGE_HEAD` present, this commit concludes the merge.

## Goals / Non-Goals

**Goals:**
- No send-back loop without a bound. A ticket ends at `needs-human` after `max_sendbacks`, or earlier through its attempts.
- Gate, review and merge always see a branch that contains the current base.
- Every gate failure and flaky pass names the tests when the output allows it.

**Non-Goals:**
- Ticket notes in the prompt. The docs say human instructions belong in the description, or come as findings.
- An integration branch per change (`6ld`), and merging outside the main checkout (`27o`).
- Changing pytest's output, for example forcing `-v` or `-rf` in the gate command. The command stays the operator's.

## Decisions

### 1. `sync_with_base` gets a mode; one helper `ensure_base`

- **`sync_with_base(db, path, *, leave_conflict=False)`**: unchanged except on a conflict with `leave_conflict=True`, where the merge stays in progress and the result says `"conflict"`. Only the start of a work attempt passes `True`. The worktree is clean there by the existing check. A dirty worktree, left over from an earlier attempt, still skips the merge. Decision 3 catches it after the agent's commit.
- **`ensure_base(db, path) -> (state, paths)`**, with `state` being `"ok"`, `"merged"` or `"conflict"`:
  - `git merge-base --is-ancestor <base> HEAD` true → `"ok"`;
  - else `git merge --no-edit <base>`; on success `"merged"`;
  - on a conflict, read the unmerged paths with `git diff --name-only --diff-filter=U`, run `git merge --abort` and return `"conflict"` with those paths.

  It runs on a clean worktree only, after orch's own commit.

**Alternative:** let the agent run `git merge` itself, as the finding says today. That is what failed in `7gh.21`, so it was rejected.

### 2. Prompts and the start-of-attempt finding

When `sync_with_base` leaves a conflict, `process_work` puts at the top of the findings: "A merge of `<base>` into your branch is in progress with conflicts in: <paths>. Resolve them first: edit the files, remove the conflict markers, `git add` them. Do not commit and do not abort the merge; orch concludes it."

`worker.md` and `tester.md` get one run rule saying the same, in general terms: if `git status` shows a merge in progress, resolve it before any other work. First lines and spec headings stay unchanged.

### 3. Post-run checks in `process_work`, in this order

1. **Unresolved merge.** `git ls-files -u` is non-empty, or `git diff --check HEAD` reports "leftover conflict marker". Then `fail(... "base merge not resolved: <paths>")`: no commit, no gate, no review. `git diff --check` is git's own conflict-marker detection, so orch needs no own pattern.
2. **`commit_all`.** This also concludes a resolved merge.
3. **`ensure_base`.** `"merged"` continues. `"conflict"` (the base moved during the run) is a send-back (Decision 5): finding with the paths, no attempt counted, no gate.
4. **Unchanged after a send-back.** See Decision 6.
5. **Gate, then review,** as today.

### 4. Base check before a review run and before the merge gate

- **`process_review`** calls `ensure_base` on the implementer's worktree before the reviewer runs. `"merged"` continues, and the reviewer sees the merged branch. `"conflict"` reopens the implementer through the same path as `changes_requested`, with the conflict finding, closes the review ticket as superseded, and counts a send-back.
- **`do_merge`** replaces its `sync_with_base` call with `ensure_base`. `"conflict"` keeps today's kind `conflict`, which goes to `reopen_after_merge_failure`, now counted.

### 5. Send-back counter

- `st["sendbacks"]` (default 0) counts every send-back:
  - `reopen_after_merge_failure` (conflict, gate, timeout);
  - the review-time conflict;
  - the post-run base conflict of Decision 3.
- Before sending back, orch checks `st["sendbacks"] >= max_sendbacks`. When it is reached, it calls `needs_human(db, tid, "send-back limit reached: <first line of finding>")`, leaves `ready-to-merge` removed and the finding in `st["findings"]`, and does not reopen.
- `escalate` and replans do not reset it (unlike `attempts`).
- Every send-back also appends `Sent back: <first 300 chars>` to `history`, so the agent's "Earlier failed attempts" section shows it.
- `config._check_general` validates `max_sendbacks` as an int ≥ 1. The default is 3: it stops the `4ie.25` case after three cycles instead of eight, and Decision 6 usually stops it after one.

### 6. "No change after send-back"

- On every send-back orch stores `st["sent_back"] = {"tree": <HEAD^{tree}>, "base": <rev-parse base>}`.
- In `process_work`, after step 2 of Decision 3 and before `ensure_base`: if `HEAD^{tree}` equals `sent_back["tree"]` and the base equals `sent_back["base"]`, then `fail(... "no change after send-back")`, with no gate (and thus no gate reuse) and no review.
- Any other outcome clears `st["sent_back"]`.
- When the base moved, `ensure_base` merges and the gate runs on the new tree, because a changed base can fix a failing merge gate.

### 7. Gate output on timeout and test ids

- **`util.sh(group=True)`** attaches the output read so far to the `TimeoutExpired` it raises (`exc.output`). `_gate_once` returns it.
- **`_execute_gate`** writes `Acceptance gate timed out (<cmd>) after <timeout_s> s; last output:\n<tail 2500>`.
- **`gitops.gate_test_ids(out) -> list[str]`:**
  - match lines with `^(FAILED|ERROR) (\S+)`;
  - keep the id only if it fullmatches `[A-Za-z0-9_./:\[\]-]{1,200}`;
  - at most 10, in order, without duplicates.

  The ids are text for findings, history and logs only.
- **Finding format:** `Acceptance gate failed (<cmd>). Failing tests: a, b. Reproduce with: <cmd>.\n<tail>`. For a send-back, it is prefixed by `After merging <base>:` as today.

### 8. Flaky record with names

`_record_flaky` uses the ids of the first run:
- log `<tid>: gate flaky: <ids or "names not found"> (<cmd>)`;
- history `Gate flaky: <ids> (<cmd>)`;
- `emit("gate_flaky", db, ticket, command, output, tests=ids)`;
- `flaky_note` writes the ids on the entry's first line.

The new hook keyword is additive. A handler without `**kwargs` raises and is logged, but never stops the loop (`hooks.emit`). `docs/extending.md` documents the keyword.

### 9. ADR-0018 "Send-back integrity"

It records Decisions 1–8. It amends ADR-0013 (an unchanged tree after a send-back is not gated and not reused) and ADR-0006 (a fourth bound, `max_sendbacks`, next to attempts, review rounds and replans).

## Risks / Trade-offs

- **[Risk]** An agent commits the merge itself, despite the prompt. → Harmless: the branch then contains the base, and `ensure_base` returns `"ok"`.
- **[Risk]** An agent aborts the merge. → The post-commit `ensure_base` merges again. A conflict is a send-back, counted.
- **[Risk]** `git diff --check` also reports whitespace errors. → Only lines containing "leftover conflict marker" count.
- **[Risk]** The review-time merge changes the tree after the attempt gate passed. → The merge gate runs the full suite on the merged tree anyway, and gate reuse is keyed by tree, so nothing stale is reused.
- **[Trade-off]** The send-back limit adds `needs-human` cases that used to loop. That is the point. The notification names the reason.
- **[Risk]** Ids from agent-written test output are untrusted text. → They are charset- and length-limited, and only shown and stored (agent output is untrusted data, AGENTS.md).

## Migration Plan

Additive. Existing state files have no `sendbacks` or `sent_back` and start at 0 and none. Existing `orch.toml` files get `max_sendbacks = 3`. No rollback steps beyond reinstalling the previous version.
