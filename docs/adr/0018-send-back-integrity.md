# ADR-0018: Send-back integrity — base sync left to the agent, a send-back bound and named failing tests

Status: Accepted · Date: 2026-10-14 · Amends ADR-0013 Decision 2 (gate reuse: an unchanged tree after a send-back is neither gated nor reused) and ADR-0006 Decision 2 (a fourth bound, `max_sendbacks`, next to attempts, review rounds and replans) · Builds on ADR-0006 (loop safeguards, environment failures), ADR-0011 (merge gate), ADR-0013 (gate stages, rerun, flaky record), ADR-0015 (failure classes)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md): consequence 'base moves only via --no-ff merge in do_merge' replaced by merge_into; [ADR-0157](0157-conflict-sendback-budget.md) (D5): base conflicts use max_conflict_sendbacks; human release renews budget.

## Context

A ticket is *sent back* when orch hands it to its implementer again after the work was accepted once: a merge conflict or a failed merge gate in `gitops.do_merge` (`reopen_after_merge_failure`). Two kinds of send-back can loop without bound, and the implementer often cannot see why it was sent back (`openspec/changes/sendback-integrity/proposal.md`, "Why").

- **Base conflicts are dropped (`beads-orch-52r`, observed 2026-10-07 on `7gh.21`).** `gitops.sync_with_base(db, path)` (gitops.py:83) does nothing on a dirty worktree; otherwise it runs `git merge --no-edit <base>` and on a conflict `git merge --abort` and returns `False`. At the start of `process_work` (kinds.py:212) that `False` only becomes a finding: "Merging `<base>` into your branch conflicts: run `git merge <base>` and resolve." Nothing checks afterwards whether the agent merged. In `7gh.21` the next agent added tests instead, the gate ran green on the old base, the reviewer approved, and `orch approve` failed again on the same conflict (`do_merge`, gitops.py:434, kind `conflict`), in a cycle that only a human ended.
- **Merge-gate send-backs are unbounded (`beads-orch-5yp`, observed 2026-10-13/14 on `4ie.25`).** After merging develop, the merge gate hung in another ticket's test and hit the 1 h timeout. `reopen_after_merge_failure(db, i, s, why)` (gitops.py:484) removes `ready-to-merge`, moves `impl-*` to `impl-complex`, overwrites `st["findings"]` and reopens; it counts nothing and writes no history entry. The implementer changed nothing, the attempt gate was reused for the unchanged tree (ADR-0013 Decision 2), a new Opus security review passed, and the merge gate hung again: 8 merge-gate timeouts between 19:00 and 02:38 (about 9 h of compute, 8 reviews, 8 notifications). It stopped only because a network outage escalated the ticket.
- **Gate output does not name the failing test.** `_gate_once` returns `(None, "", False)` on `TimeoutExpired`, although `util.sh(group=True)` already attaches the output read so far to the exception (`exc.stdout`, `exc.stderr`); so a timeout keeps no output at all. A failure keeps `out[-2500:]` (or `out[-1200:]` per run with a rerun), which often shows test source instead of pytest's `FAILED` lines. A flaky pass logs `gate flaky — failed, passed on rerun (<cmd>)` and `beads.flaky_note` appends a raw output tail to "Flaky tests in the <db> gate" (`m0v`), so finding the two flaky REQ-66 tests on 2026-10-14 took a manual search.
- **Statistics:** 6 of the 16 tickets of `4ie` and `79i` that were not first time right were sent back after merging develop: the gate failed on the merged tree, or the merge conflicted (`docs/run-statistics.md`, snapshot 2026-10-14).

Today's per-ticket state (`state.tstate`) holds `attempts`, `review_rounds`, `replans`, `history`, `findings`, `branch`, `gate_ok`, `last_gate` and `session`. `escalate` and a replan reset `attempts` and `review_rounds`; only `replans` survives (ADR-0006 Decision 2). `commit_all(path, subject, body)` is `git add -A` plus `git commit` when something is staged; with `MERGE_HEAD` present that commit concludes a merge.

This ADR records Decisions 1–8 of `openspec/changes/sendback-integrity/design.md` (delta specs `base-sync` (new), `escalation`, `acceptance-gate`, `environment-failures`) with its Risks and Migration Plan, and the two amendments of its Decision 9. Where the design leaves a detail open, this ADR fixes it and says so ("Fixed here"). The threat model and requirement text are written by the security-architect ticket of the epic; this ADR names the untrusted inputs and their controls.

## Decision

### 1. `sync_with_base` gets a mode; one helper `ensure_base`

```python
def sync_with_base(db: str, path: str, *, leave_conflict: bool = False) -> bool | str:
    """Merge the base into a clean branch. True: merged or nothing to do (dirty worktree);
    False: conflict, merge aborted; "conflict": conflict left in progress (leave_conflict only)."""


def ensure_base(db: str, path: str) -> tuple[str, list[str]]:
    """("ok" | "merged" | "conflict", unmerged paths). Makes the branch contain the current base."""
```

- **`sync_with_base(..., leave_conflict=False)`** is today's behaviour, unchanged. With `leave_conflict=True` a conflicting merge is **not** aborted: the conflict markers, the unmerged paths and `MERGE_HEAD` stay, and the result is the string `"conflict"`. Only the start of a work attempt (`process_work`) passes `True`. A dirty worktree, left over from an earlier attempt, still skips the merge and returns `True`; Decision 3 catches it after the agent's commit.
- **`ensure_base`**:
  1. `git merge-base --is-ancestor <base> HEAD` exits 0 → `("ok", [])`;
  2. else `git merge --no-edit <base>`; exit 0 → `("merged", [])`;
  3. else read the unmerged paths with `git diff --name-only --diff-filter=U`, run `git merge --abort` and return `("conflict", paths)`.

  It runs on a clean worktree only, after orch's own commit. **Fixed here (error paths):** any non-zero exit of `--is-ancestor` (1 or an error) counts as "not contained" and leads to the merge; a non-zero `git merge` without unmerged paths (a dirty tree, a missing base ref) is a `"conflict"` with an empty path list, and `git merge --abort` runs only when `git rev-parse -q --verify MERGE_HEAD` succeeds. Callers render an empty list as `(no paths reported)`.

Rejected: the agent runs `git merge` itself (see Rejected alternatives).

### 2. The start-of-attempt finding and the prompt rule

When `sync_with_base(db, path, leave_conflict=True)` returns `"conflict"`, `process_work` reads the unmerged paths (`git diff --name-only --diff-filter=U`, joined with `", "`) and puts this text **at the top** of `st["findings"]` (above any existing findings, separated by a blank line), verbatim:

> A merge of `<base>` into your branch is in progress with conflicts in: <paths>. Resolve them first: edit the files, remove the conflict markers, `git add` them. Do not commit and do not abort the merge; orch concludes it.

`prompts/worker.md` and `prompts/tester.md` each gain one run rule saying the same in general terms: if `git status` shows a merge in progress, resolve it before any other work (edit, remove the markers, `git add`), and neither commit nor abort it. Their first lines and spec headings stay unchanged (the fake agent recognises roles by them).

### 3. Post-run checks in `process_work`, in this order

After a run with result `status == "done"` (and after the `defect` branch, which is unchanged), `process_work` runs:

1. **Unresolved merge.** `git ls-files -u` is non-empty, or a line of `git diff --check HEAD` ends in `:<n>: leftover conflict marker`. Then `fail(db, i, role, rc, s, "base merge not resolved: <paths>")`, where `<paths>` are the unique paths of `ls-files -u` plus the file name of each marker line (a line ending in `:<n>: leftover conflict marker`; the name is the longest candidate from `git diff --name-only -z HEAD` that precedes the line number, since `diff --check` prints names unquoted and a name may hold `:` or a newline; the text before the line number is used only when that call failed), in order of appearance, joined with `", "`. No commit, no gate, no review. `git diff --check` is git's own conflict-marker detection, so orch needs no own pattern; whitespace errors it also reports are ignored (only lines ending in `:<n>: leftover conflict marker` count, so a content line such as `+evil: leftover conflict marker` printed for a whitespace error does not). Marker lines are read only while a base merge is involved (the start-of-attempt merge conflicted, or `MERGE_HEAD` exists at the check), because git also reports a legitimate 7-character `=======` line, such as a reST setext underline, as a leftover marker; without a merge only `ls-files -u` counts.
2. **`commit_all`.** It also concludes a resolved merge. **Fixed here:** `commit_all` commits when something is staged **or** `MERGE_HEAD` exists (`git rev-parse -q --verify MERGE_HEAD`), so a resolution that keeps the branch's side of every file (nothing staged against `HEAD`) still concludes the merge.
3. **Unchanged after a send-back** (Decision 6). **Fixed here:** this check runs between `commit_all` and `ensure_base`, as design Decision 6 says ("after step 2 … and before `ensure_base`"); the design's numbered list shows it as step 4, which would let a base merge change the tree before the comparison.
4. **`ensure_base`.** `"ok"` and `"merged"` continue. `"conflict"` (the base moved during the run and conflicts) is a send-back (Decision 5) with the finding `Merging <base> into your branch conflicts after your run in: <paths>.`; no attempt is counted, no gate runs.
5. **Gate, then review,** as today. The gate therefore always runs on a branch that contains the current base (the spec's "before it creates a review").

Today the gate runs before `commit_all` (`run_gate` stages into a temporary index, ADR-0013 Decision 2). With this order the gate runs after it; the tree id is the same because the worktree is clean, and `note_gate_commit` still fills the commit from `HEAD`. The commit subject and body stay the same; a gate failure now leaves a commit on the ticket branch, which the next attempt builds on (it did so already with the uncommitted files).

### 4. Base check before a review run and before the merge gate

- **`process_review`** calls `ensure_base(db, path)` on the implementer's worktree after `_select_tool` returned a tool and before `set_status(db, rid, "in_progress")`. `"ok"` and `"merged"` continue; after `"merged"` the reviewer sees the merged branch. `"conflict"`:
  - removes the review from `s["reviews"]`, removes `awaiting-review` from the implementer, closes the review ticket with `Superseded: <base> conflicts with the branch`;
  - sends the implementer back (Decision 5) with the finding `Merging <base> into <branch> conflicts in: <paths>.`; `review_rounds` is **not** incremented (it is not a review verdict); the implementer's status becomes `open` as in the `changes_requested` path;
  - returns without running the reviewer.
- **`do_merge`** replaces its `sync_with_base` call with `ensure_base`. `"conflict"` returns today's kind `conflict` with `Merging <base> into <branch> conflicts in: <paths>. Merge it and resolve the conflicts.`; the callers (`merge_or_hold`, `loop`, `cli.cmd_approve`) pass it to `reopen_after_merge_failure`, which now counts it.

### 5. Send-back counter and bound

**State.** `st["sendbacks"]: int` (absent = 0) counts every send-back of a ticket to its implementer:

- `reopen_after_merge_failure` (merge conflict, merge-gate failure, merge-gate timeout);
- the review-time conflict (Decision 4);
- the post-run base conflict (Decision 3, step 4).

**One helper** in `gitops` (it sits below `kinds` and is used by both):

```python
def send_back(db: str, i: dict, s: dict, why: str, path: str | None = None) -> bool:
    """Count a send-back of i to its implementer; False (needs-human, nothing sent) at the limit."""
```

1. `st = tstate(s, db, i["id"])`; `first = why.splitlines()[0] if why else ""`.
2. `st["findings"] = why`; `st["history"].append(f"Sent back: {why[:300]}")` (the agent's "Earlier failed attempts" section shows it).
3. If `st.get("sendbacks", 0) >= C.general.get("max_sendbacks", 3)`: remove `ready-to-merge`, call `needs_human(db, tid, f"send-back limit reached: {first}")`, return `False`. No role change, no send-back notification, no status change by the helper.
4. Else `st["sendbacks"] += 1`, record `st["sent_back"]` (Decision 6, from `path` or `wt_path(db, tid)`), return `True`; the caller then does its own reopening.

`reopen_after_merge_failure` calls `send_back` first and returns at once on `False`; otherwise it keeps today's steps (remove `ready-to-merge`, `impl-*` → `impl-complex`, `set_status(open)`, notify, log). The process_work and process_review paths set the implementer `open` themselves, as every other return of those processors does; on the limit the `needs-human` label holds the ticket (`beads.HOLD_LABELS`).

**`needs_human` moves to `gitops`** so that `send_back` can call it without a back-edge (`gitops` ← `kinds`). `kinds` imports it from `gitops` and keeps exporting the name, so `from .kinds import needs_human` (in `archive`, `loop`) and tests keep working. The function body is unchanged.

**Not reset.** `escalate` and replans reset `attempts` and `review_rounds` only; nothing resets `sendbacks` (like `replans`, ADR-0006 Decision 2).

**Config.** New optional `[general] max_sendbacks`, default `3`. `config._check_general` validates it at load and on reload: an `int` (not `bool`) ≥ 1, else `ConfigError` naming the key (`orch.toml: [general] max_sendbacks must be an integer >= 1, got <value!r>`; exit 2 at start, a reload logs and keeps the old config). With 3 the `4ie.25` case stops after three cycles instead of eight; Decision 6 usually stops it after one.

With the default, send-backs 1, 2 and 3 happen; the fourth becomes `needs-human` ("after the third send-back the ticket is labeled `needs-human` instead of being sent back a fourth time").

*Amendment 2026-11-08:* base conflicts (after the run, before the review, and in the merge service's base sync) count against `[general] max_conflict_sendbacks` in the counter `conflict_sendbacks`, not against `max_sendbacks`, which keeps red and timed-out merge gates; a human release renews a used-up send-back counter. See [ADR-0157](0157-conflict-sendback-budget.md).

### 6. "No change after send-back"

- On every counted send-back (`send_back` step 4) orch stores `st["sent_back"] = {"tree": <git rev-parse HEAD^{tree}>, "base": <git rev-parse <base>>}`, both run in the ticket worktree. If either call fails (empty output), `sent_back` is removed instead of written, so the check below cannot fire on bad data.
- In `process_work`, step 3 of Decision 3: if `st["sent_back"]` is a dict and the current `HEAD^{tree}` equals its `tree` and the current base commit equals its `base`, then `fail(db, i, role, rc, s, "no change after send-back")`: no gate (so no gate reuse, ADR-0013 Decision 2 does not apply) and no review. `sent_back` stays, so a second unchanged run is another failed attempt and the attempts escalate as usual.
- **Fixed here ("any other outcome clears `st["sent_back"]`"):** it is removed when the check runs and does not fire (tree or base differs). Runs that end before step 3 (agent failure, `defect`, unresolved merge) are failed or diverted attempts already and leave it in place.
- When the base moved, the check does not fire; `ensure_base` merges and the gate runs on the new tree, because a changed base can fix a failing merge gate.

### 7. Gate output on timeout and test ids

- **`util.sh(group=True)`** already attaches the output read so far to the `TimeoutExpired` it raises (`exc.stdout`, `exc.stderr`, ADR-0006 Decision 5 amendment). Nothing changes in `util`. **`_gate_once`** returns it: on `TimeoutExpired` it returns `(None, (e.stdout or "") + (e.stderr or ""), False)`.
- **`_execute_gate`** writes on a first-run timeout, verbatim: `Acceptance gate timed out (<cmd>) after <timeout_s> s; last output:\n<out[-2500:]>`. A rerun timeout keeps `Rerun timed out (<gate_rerun>)` (ADR-0013 Decision 3).
- **Test ids:**

  ```python
  _ID_LINE = re.compile(r"^(FAILED|ERROR) (\S+)", re.MULTILINE)
  _ID_OK = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")


  def gate_test_ids(out: str) -> list[str]:
      """Test ids from pytest summary lines; display only, never an argument (REQ-6)."""
  ```

  - match lines with `^(FAILED|ERROR) (\S+)`;
  - keep the id only if `_ID_OK.fullmatch(id)`;
  - at most 10, in order of appearance, without duplicates.

  The ids are text for findings, history and logs only; they are never executed, never passed as an argument and never select tests (the rerun stays the operator's `gate_rerun`, ADR-0013 Decision 3).
- **Finding format** for a code failure: `Acceptance gate failed (<cmd>). Failing tests: a, b. Reproduce with: <cmd>.\n<tail>`, with the ids from the whole output of the failing run (`gate_test_ids(out)`, not only the tail). **Fixed here:** without ids the sentence `Failing tests: …` is left out (`Acceptance gate failed (<cmd>). Reproduce with: <cmd>.\n<tail>`). The tails stay as today: `out[-2500:]`, or `out[-1200:]` for the first run when a rerun follows (`… Reproduce with: <cmd>.\n<tail1>\nRerun failed (<gate_rerun>):\n<tail2>`). Setup failures (`gate setup failed (exit N)`) and `env` failures keep their text. For a send-back, `do_merge` prefixes it with `After merging <base>: ` as today. The history gets the same text through `fail` or `send_back`, so the ids precede the tail there too.

### 8. Flaky record with names

`_execute_gate` returns, for a pass on rerun, `(True, "", "code", (out[-2000:], gate_test_ids(out)))`: the first run's tail and ids. `_record_flaky(db, i, cmd, tail1, ids, st)`:

- logs `<tid>: gate flaky: <", ".join(ids) or "names not found"> (<cmd>)`;
- appends to `st["history"]` `Gate flaky: <ids or "names not found"> (<cmd>)` (when `run_gate` got `st`);
- emits `emit("gate_flaky", db=db, ticket=i, command=cmd, output=tail1, tests=ids)`;
- calls `beads.flaky_note(db, tid, cmd, tail1, tests=ids)`, which writes `", ".join(ids)` as the entry's first line, followed by today's entry (`<date> <tid> <cmd>` and the fenced tail); without ids the entry is today's.

The hook keyword `tests` (a `list[str]`, possibly empty) is additive. A handler without `**kwargs` raises a `TypeError`, which `hooks.emit` catches and logs; it never stops the loop and never changes the gate's verdict. `docs/extending.md` documents the keyword.

## Rejected alternatives

- **The agent runs `git merge <base>` itself,** as today's finding says. That is what failed in `7gh.21`: the agent did other work, and nothing checked it (Decision 1).
- **Forcing `-rf`, `-v` or another output format into the operator's gate command** so that test names are always printed. The gate command belongs to the operator (`test_command`, `TEST:` line, `gate_rerun`); orch reads what pytest prints by default in its short summary and degrades to "no ids" for other runners (Decision 7).
- **Resetting `sendbacks` on `escalate` or a replan,** like `attempts`. The `4ie.25` loop crossed role changes; a counter that resets with them bounds nothing (Decision 5).
- **Reusing the gate result for an unchanged tree after a send-back.** That is how `4ie.25` reached the merge gate again without any change; the unchanged run now fails before the gate (Decision 6).

## Consequences and risks

- **Risk: an agent commits the merge itself, despite the prompt.** Harmless: the branch then contains the base, and `ensure_base` returns `"ok"`.
- **Risk: an agent aborts the merge.** The post-commit `ensure_base` merges again. A conflict there is a send-back, counted.
- **Risk: `git diff --check` also reports whitespace errors.** Only lines ending in `:<n>: leftover conflict marker` count; the name is matched against the `--name-only -z` candidates.
- **Risk: the review-time merge changes the tree after the attempt gate passed.** The merge gate runs the full suite on the merged tree anyway, and gate reuse is keyed by tree (ADR-0013 Decision 2), so nothing stale is reused.
- **Trade-off: the send-back limit adds `needs-human` cases that used to loop.** That is the point; the notification names the reason (`send-back limit reached: <first line>`).
- **Risk: ids come from agent-written test output and are untrusted text.** They are charset- and length-limited, at most 10, and only shown and stored (AGENTS.md: agent output is untrusted data). Gate output is matched only by the anchored line pattern, never evaluated (REQ-6).
- **Untrusted inputs and their controls (for the security-architect ticket):**
  - *gate output parsed for test ids*: anchored pattern, `fullmatch` charset `[A-Za-z0-9_./:\[\]-]`, 200 characters, 10 ids; display and storage only; `bd` receives them inside one list argument (no shell), as the existing flaky tail;
  - *agent-resolved merge state*: orch does not trust the agent's claim that it resolved the merge; it checks `git ls-files -u` and `git diff --check HEAD` itself, concludes the merge with its own commit, and then requires `git merge-base --is-ancestor <base> HEAD` before gate, review and merge. Unmerged paths become finding text only. The merge itself still happens only in the ticket worktree; the dispatcher still commits to a base branch only through the `--no-ff` merge in `do_merge`, and never pushes.
- **New contract surfaces (additive):** the config key `[general] max_sendbacks`; the state fields `st["sendbacks"]` and `st["sent_back"]`, which older versions ignore; the `gate_flaky` keyword `tests`; finding, history and log texts of Decisions 2–8; the prompt run rule in `worker.md` and `tester.md`; the fake-agent marker `FAKE_RESOLVE: ours|theirs`. No result-file field and no hook event is added or removed.
- **Behaviour change (not BREAKING for `orch.toml` or result files):** a ticket that used to loop now reaches `needs-human` after `max_sendbacks` send-backs, or earlier through its attempts; a base conflict at the start of an attempt reaches the agent as an in-progress merge instead of an aborted one.
- **Hooks:** no new event; the new keyword goes through `hooks.emit`, so a plugin hook still cannot stop the loop.
- **No new dependency** (ADR-0004): `re` and `subprocess` only.

## Implementation guidance

Work packages map to `openspec/changes/sendback-integrity/tasks.md`. Packages 2.1, 2.2, 2.3, 3.1, 3.2, 4.1, 4.2 and 4.3 are `security-sensitive` (they change git operations, touch the gate or parse gate output); 5.1 changes bundled prompts (a contract, not security-sensitive); 3.3 is docs-only. Loop behaviour is proved end to end in `tests/test_flow.py` with the fakes, not by mocking internals.

**Touch points:**

| File | Change |
|---|---|
| `src/beads_orch/gitops.py` | `sync_with_base(..., leave_conflict=False)`, `ensure_base`, `unmerged_paths(path) -> list[str]`, `unresolved_merge(path) -> list[str]` (Decision 3 step 1), `commit_all` concludes a merge with `MERGE_HEAD`, `send_back`, `needs_human` (moved from `kinds`), `reopen_after_merge_failure` via `send_back`, `do_merge` via `ensure_base`, `_gate_once` timeout output, `_execute_gate` timeout and failure texts, `gate_test_ids`, `_record_flaky(db, i, cmd, tail1, ids, st)` |
| `src/beads_orch/kinds.py` | `process_work`: `leave_conflict=True` and the Decision 2 finding; the post-run order of Decision 3 with the unchanged check (Decision 6) and the post-run send-back; `process_review`: `ensure_base` before the run (Decision 4); `needs_human` imported from `gitops` and re-exported |
| `src/beads_orch/util.py` | none: `sh(group=True)` already attaches `stdout`/`stderr` to `TimeoutExpired`; only `_gate_once` must read it |
| `src/beads_orch/state.py` | `tstate` defaults gain `"sendbacks": 0`; `sent_back` stays absent until set (readers use `.get`) |
| `src/beads_orch/config.py` | `_check_general` validates `max_sendbacks` |
| `src/beads_orch/beads.py` | `flaky_note(db, tid, cmd, tail, tests=())` |
| `src/beads_orch/hooks.py` | no change (`gate_flaky` stays in `EVENTS`) |
| `src/beads_orch/prompts/worker.md`, `tester.md` | the run rule of Decision 2; first lines and spec headings unchanged |
| `src/beads_orch/templates/orch.toml` | `# max_sendbacks        = 3    # send-backs per ticket before it goes to needs-human` next to `max_replans` |
| `tests/fakes/agent` | marker `FAKE_RESOLVE: ours\|theirs`: before its usual work, for each path of `git diff --name-only --diff-filter=U`, `git checkout --ours\|--theirs -- <path>` and `git add -- <path>`; it never commits and never aborts. Without the marker it leaves a merge in progress untouched. Existing markers unchanged |
| `docs/extending.md` | `max_sendbacks` in the `[general]` table with its compatibility note; `tests` in the `gate_flaky` row; the flaky log line |
| `docs/architecture.md` | a ticket's life (base merge left to the agent, post-run checks, base check before review and merge), failure handling (send-backs counted, the fourth bound, "no change after send-back"), the state table (`sendbacks`, `sent_back`) |

**Signatures:**

```python
# gitops.py
def sync_with_base(db: str, path: str, *, leave_conflict: bool = False) -> bool | str: ...
def ensure_base(db: str, path: str) -> tuple[str, list[str]]: ...  # "ok" | "merged" | "conflict"
def unmerged_paths(path: str) -> list[str]: ...  # git diff --name-only -z --diff-filter=U
def unresolved_merge(
    path: str,
) -> list[str]: ...  # ls-files -u paths + leftover-marker files; [] = resolved
def commit_all(path: str, subject: str, body: str) -> None: ...  # also commits with MERGE_HEAD
def needs_human(db: str, tid: str, why: str) -> None: ...  # moved from kinds, body unchanged
def send_back(db: str, i: dict, s: dict, why: str, path: str | None = None) -> bool: ...
def reopen_after_merge_failure(db: str, i: dict, s: dict, why: str) -> None: ...
def gate_test_ids(out: str) -> list[str]: ...
def _gate_once(
    db, path, setup, command, timeout
) -> tuple[int | None, str, bool]: ...  # output kept on timeout
def _execute_gate(db, cmd, path) -> tuple[bool, str, str, tuple[str, list[str]] | None]: ...
def _record_flaky(db, i, cmd, tail1, ids, st=None) -> None: ...


# beads.py
def flaky_note(db: str, tid: str, cmd: str, tail: str, tests: Sequence[str] = ()) -> str: ...
```

**`process_work` after a `done` result** (pseudocode, names as above):

```python
if bad := unresolved_merge(path):
    return fail(db, i, role, rc, s, f"base merge not resolved: {', '.join(bad)}")
commit_all(path, subject, body)
sb = st.get("sent_back")
if (
    isinstance(sb, dict)
    and sb.get("tree") == _head(path, "HEAD^{tree}")
    and sb.get("base") == _head(path, base)
):
    return fail(db, i, role, rc, s, "no change after send-back")
st.pop("sent_back", None)
state_, paths = ensure_base(db, path)
if state_ == "conflict":
    if send_back(
        db, i, s, f"Merging {base} into your branch conflicts after your run in: {...}.", path
    ):
        log(...)
    set_status(db, tid, "open")
    return
# gate (env → needs_human as today; code → fail), note_gate_commit, findings = None, review or merge
```

The defect branch, the env/tool branch and the open-question branch run before this and are unchanged.

**Proving tests** (each ticket names its own):

- `tests/test_gitops.py` (unit, temporary git repos): `sync_with_base(leave_conflict=True)` leaves `MERGE_HEAD` and the unmerged path; `leave_conflict=False` still aborts; `ensure_base` returns `ok`, `merged`, and `conflict` with the paths and no `MERGE_HEAD` afterwards; `commit_all` concludes a merge resolved to "ours"; `unresolved_merge` for an unmerged path, a staged file with markers, and a whitespace-only `--check` error (→ `[]`); `gate_test_ids` for `FAILED`/`ERROR` lines, an id with a character outside the set (dropped), 12 ids (capped at 10), duplicates, output without summary lines (`[]`).
- `tests/test_flow.py` (fakes): "Conflict at the start of an attempt" (prompt holds the Decision 2 text), "Agent ignored the conflict" (failed attempt `base merge not resolved: README.md`, no gate), "Agent resolved the conflict" (`FAKE_RESOLVE: ours`, gate runs, base is an ancestor), "Base moved during the review", "Conflict before the merge gate" (send-back counted), a merge gate that always fails ending at `needs-human` after the third send-back, escalation and replan not resetting `sendbacks`, "Implementer changes nothing" (no gate, no review ticket), "Base moved" (gate runs), "Timeout keeps output" (a gate that prints, then sleeps past a short `timeout_s`), "Flaky test named in the log" and a raising `gate_flaky` handler.
- `tests/test_config.py`: `max_sendbacks = 0`, `"3"` and `true` exit 2 naming the key; a missing key behaves as 3.
- `tests/test_prompts.py`: the run rule in rendered `worker.md` and `tester.md`; the fake agent still recognises every role.

Existing tests that assert `Merging <base> into your branch conflicts: run \`git merge …\`` or `gate flaky — failed, passed on rerun` change with the ticket that changes the text; per the 2026-10-12 decision on ADR-0013 tests, they are rewritten to prove their original requirement, not deleted.

**Error paths:** a failing `rev-parse` while storing `sent_back` removes it (no false "no change"); a non-zero `--is-ancestor` leads to a merge attempt; a merge failure without unmerged paths is a `conflict` with `(no paths reported)`; a raising `gate_flaky` handler is logged by `emit`; an exception from `flaky_note` is logged as today (`could not record flaky gate`) and the gate still passes; a failing `git diff --check` call (exit other than 0 or 2, or an exception) counts as "no markers" and `ls-files -u` still decides; a failing `git diff --name-only` call means no candidates, and the marker line's text before the line number is the name.

**Changelog** (by the implementation, package 3.3): `changelog.d/+sendback-integrity.changed.md` (ticket loops end at `needs-human`; base conflicts are left for the agent) and an `added` fragment for `max_sendbacks` and the named failing tests.

## Migration

1. Additive. Existing state files have no `sendbacks` or `sent_back`; they start at 0 and none. An older version ignores both fields after a rollback.
2. An `orch.toml` without the key behaves as `max_sendbacks = 3`. No workspace has to change its configuration; a workspace that wants the old unbounded behaviour cannot get it, only a higher limit.
3. Behaviour change: tickets that used to loop between send-back and merge now reach `needs-human`. Not BREAKING for `orch.toml` or result files; no `removed` fragment.
4. Plugins with a `gate_flaky` handler without `**kwargs` should add `tests` or `**kwargs`; until then the handler's error is logged on each flaky pass and the loop continues.
5. Copied prompts (`orch prompts --copy`) do not get the new run rule; operators who copied `worker.md` or `tester.md` add it by hand. orch's checks (Decision 3) work without it.
6. Rollback: reinstall the previous version; no state migration.
