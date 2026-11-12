# ADR-0030: Short commands, recorded approvals and manual pauses

Status: Accepted · Date: 2026-10-21 · Builds on ADR-0007 (Decision 4: dispatcher commands refused inside an agent run), ADR-0015 (Decision 4: provider pauses, `orch unpause`), ADR-0019 (integration branches, the change merge, `merge_into`), ADR-0020 (test tiers, no wall-clock assertions), ADR-0024 (approval policy, REQ-130 `decided=<tip>`), ADR-0026 (pipeline holds, `human_approval`), ADR-0029 (format). Supersedes in part ADR-0024 and ADR-0026 only where they say that `orch approve` merges (see Decision 2)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0045](0045-office-hours.md) (D3): a schedule hold skips the merge pass, approved merges included; [ADR-0047](0047-threat-model-measures.md) (D2, D6): approve and pending output show the bound tip; [ADR-0090](0090-review-requests.md) (D2): a provider approval of a review request also writes the approvals record; [ADR-0138](0138-admission-manager.md) (D5): drain beside pause --all; pauses answered by AdmissionManager.hold. Edited in place: 2026-11-06: D5 note on the drain of ADR-0138.

## Context

On 2026-10-20 the user ran `orch approve beads-orch-c3xj` in a second terminal while `orch run` ran in the first. The command ran the whole merge in the calling process: base sync, the full merge gate of about 7 minutes, `merge_into`, a possible send-back. The user expected it to record the approval and let `orch run` do the work (`openspec/changes/short-commands/proposal.md`, "Why", candidates `beads-orch-ubxf` and `beads-orch-kgmg`):

- **User rule (`beads-orch-ubxf`):** the only long-running command is `orch run`. Every other command changes, checks or prints state and exits. `orch doctor` is the one exception: it may run as long as its checks need (`--gate`, `--live`), and it writes nothing.
- **`cmd_approve` is the only command that breaks the rule.** It is also the only path that runs a merge gate outside the loop. So two gates can run at once in one workspace, and a merge started by `orch approve` races with the loop's own merge pass.
- **A pause can be ended by hand but not started (`beads-orch-kgmg`).** orch sets a provider pause only on a usage limit or a network failure. The user wants `orch pause` as the counterpart of `orch unpause`, and a way to hold all new agent runs before maintenance, a reinstall or a standby without stopping `orch run`.

Code facts this ADR fits (develop at 3f83719):

- **Approve.** `cli.cmd_approve(a)` (`cli.py:345`) runs `preflight.shell_check(C)`. Then, for each id, it runs `find_db`, `issue` and the `ready-to-merge` check (`<id>: not ready to merge, skipped.`). It takes the target from `base_of(db)` for a change epic (`change_epic(db, tid, s)`) and from `ticket_base(db, i, s)` otherwise, and then runs `do_merge(db, tid, s, target)` and `route_merge_failure`. At the end it calls `save_state(s)`. `cli.cmd_pending` (`cli.py:323`) lists `ready-to-merge` tickets with `approval.stored` decisions. `cli._changes_lines` prints `waiting for approval → orch approve <epic>`. `cli._inflight_lines` prints `Ready to merge: …` per repo.
- **Merge.** `gitops.do_merge(db, tid, s, target=None, *, decided=None)` (`gitops.py:929`) pins the worktree head after `ensure_base`. With `decided` it accepts only that tip, or orch's own base merge on it (`_base_merge_on`, `gitops.py:905`). Any other head returns `(False, "<branch> moved after the approval decision; it is decided again.", "moved")`. The same check is in `_merge_change` (`gitops.py:1039`) for a change epic, on the integration branch. `"moved"` is also returned for a target that moved twice, an integration sync that must retry, and a branch that changed while the gate ran. `MERGE_WAIT_KINDS = frozenset({"moved", "change"})` (`gitops.py:782`). For a wait kind, `route_merge_failure` (`gitops.py:1432`) re-adds `ready-to-merge` and returns `"waiting"`. For a hold kind or a change epic it calls `hold_after_env_fault` (`needs-human` next to `ready-to-merge`) and returns `"held"`. Otherwise it returns `"sent back"`. The ticket's branch is `tickets[<db>:<id>]["branch"]`, else `gitops.branch_name(i)` (`gitops.py:66`, the same rule `worktree` uses). A change's integration branch is `rec["integration_branch"]`, else `gitops.integration_branch(k)`. `gitops._head(path, rev)` returns `git rev-parse <rev>`, or `""` on failure. `gitops.ref_dir(db)` is the repository do_merge reads refs from.
- **Loop.** `loop.run` (`loop.py:660`) runs these steps on each pass: `C.reload_if_changed()`, `load_state()`, `_expire_pauses` (`loop.py:268`), the active pause set, `paused_until = {p: _until_text(e["until"])}`, the spec and change syncs, `_prune_expedited`, `_merge_pending_ready` (`loop.py:496`), `_gate_debt` (`loop.py:606`), `_summarize_waiting` (`loop.py:455`), `_rank_triggers`, `pipeline.tick`, `read_ready`, `notify_human_tasks` and finally `next_ticket` (`loop.py:381`). `_merge_pending_ready` skips `approval.forced` (pipeline holds), base merges under `require_approval = true`, human policy decisions, `needs-human` and held changes. It merges policy units with `decided=decided_tip(...)`. `pipeline.tick` runs no agent: its steps create or watch tickets, run commands through the gate path or run the release. Agent runs start only through `next_ticket` (every kind, the agentless ones included) and through `_summarize_waiting` (`kinds.summarize`).
- **State.** `state._DICT_SECTIONS` (`state.py:21`) are merged per entry in `save_state` (`state.py:167`). The other top-level keys are merged per key, and the later writer of the same entry or key wins ("s wins"). `PAUSE_HORIZON = timedelta(days=8, hours=1)` (`state.py:34`). `state.pause_entries(s, now)` (`state.py:44`) treats an entry without a valid aware `until`, or with `until` beyond the horizon, as expired and logs it once as malformed (`_MALFORMED`). `kinds.handle_unavailable(db, tid, rc, s, meta, *, has_result=False)` (`kinds.py:201`) overwrites `s["paused"][provider]` on `quota` or `network` and pops it after a run with a readable result. `cli.cmd_unpause` (`cli.py:1033`) deletes entries and prints `unpaused <p>` or `nothing paused`.
- **CLI.** `cli.build_parser` (`cli.py:1635`) binds each handler with `set_defaults(f=<handler>)`. The `expedite`/`unexpedite` pair is bound in a loop as `f=fn`, and `cli.main` (`cli.py:2109`) calls `a.f(a)`. `REFUSED_IN_AGENT_RUN` holds `run`, `plan`, `approve`, `answer`, `notify` and `unpause` (`AGENT_RUN_REFUSAL`, `cli.py:2095`). `COMPLETE_KINDS` and `_complete_values` feed `cmd_complete` (`cmd_completion`, `cli.py:1870`). `cmd_doctor` (`cli.py:1906`) is bound with `needs_config=False`.
- **Call graph today.** Two subcommand handlers reach one of `gitops.do_merge`, `gitops.run_gate`, `agents.run_agent` or `loop.run` (this ADR's call-graph rule, checked by a script against develop): `cmd_run` (through `loop.run`) and `cmd_approve` (through `do_merge`). `cmd_doctor --gate` uses `gitops.probe_gate`, not `run_gate`.
- **Tests.** About 100 e2e call sites (`test_flow.py` 25, `test_req_change_merge.py` 8, `test_req_approval_policy.py` 6, `test_req_merge_gate.py` 6, …) call `orch approve` and expect the merge to be done when the command returns. This repo runs with `integration_branches = true`.

This ADR records Decisions 1–6 of `openspec/changes/short-commands/design.md`, their rejected alternatives and its invariants. The delta specs are `specs/short-commands` and `specs/manual-pause` (ADDED), and `specs/merge-approval`, `change-integration`, `environment-failures`, `dispatcher-lifecycle`, `agent-failure-handling`, `cli-help` and `status-report` (MODIFIED). It also settles what the design leaves open: the guard's call-graph rules, the approval's tip, output and ordering, the loop's consume/keep/void rules and the tip re-binding after a base sync, the time grammar and its parser, the dispatch-pause reader and log memory, and the exact unpause, status and pending lines.

**Contract changes:**

- New command `orch pause <provider> | --all [--for DURATION | --until TIME] [--reason TEXT]`, refused inside an agent run.
- **Changed behaviour of `orch approve`:** it records an approval bound to the branch tip and exits. It runs no gate, no merge and no `preflight.shell_check`, and `orch run` merges at its next pass. A script that relied on `orch approve` merging before it returns must now wait for `orch run`. This needs a `changed` changelog fragment.
- `orch unpause` also ends manual pauses and the dispatch pause, and prints what it ended.
- State: the new dict section `approvals` (`{"<db>:<id>": {"by", "at", "tip"}}`), the new top-level field `dispatch_pause` (`{"by", "since", "until", "reason"}`, `until` may be `null`), and the pause class `manual` in `s["paused"]` entries with the new fields `by` and `since` and `until = null` allowed.
- The merge kind `approval-moved` (in `MERGE_WAIT_KINDS`).
- The `cls` field of the existing `provider_resumed` event can now be `manual`.
- Output lines of `orch approve`, `orch unpause`, `orch status` and `orch pending` (Decisions 2 and 6), and the help text of `orch approve`.

No new `orch.toml` key, no new result-file field, no new hook event, no new kind and no new module. Not BREAKING for `orch.toml` or result files.

## Decision

### 1. Only `orch run` runs long; `orch doctor` is the exception (design Decision 1)

**Rule.** A subcommand handler other than `cli.cmd_run` and `cli.cmd_doctor` SHALL NOT reach any of the four forbidden targets `gitops.do_merge`, `gitops.run_gate`, `agents.run_agent` or `loop.run` in the static call graph of `beads_orch`. The two exempt handlers are exactly `cmd_run` and `cmd_doctor`. `orch doctor` may run as long as its checks need, and it writes no Beads, git or state change (proved by task 2.2, not by the guard).

**Handlers from the parser.** The test calls `cli.build_parser()` and walks every `argparse._SubParsersAction` in `parser._actions` recursively, through `choices.values()`. It collects each subparser's `_defaults["f"]` when present. Each function object `fn` becomes the node `fn.__module__.removeprefix("beads_orch.") + "." + fn.__qualname__`. `cmd_complete`, `cmd_completion` and the `f=fn` pair `cmd_expedite`/`cmd_unexpedite` are covered because each is taken from the parser, not from the source text. A new subcommand is therefore checked without editing the test.

**Call graph.** The test builds the graph from `ast.parse` of every `src/beads_orch/*.py` file, using these rules:

- Nodes are module-level functions `<module>.<name>`. A nested function, lambda or class body inside a function belongs to that function. Methods of module-level classes are not nodes, and calls inside them are not followed.
- Edges come from every `ast.Call` inside a function body. The callee (`call.func`) counts, and so does every positional or keyword argument that is a bare `Name` or `Attribute`, because a function passed as a callback is reached. One exception: the `f=` keyword of a `set_defaults(...)` call is not an edge, so `build_parser` and `cmd_completion` do not reach every handler.
- Names resolve in this order:
  1. the function's own `from .x import y [as z]` and `from . import x [as z]` statements (local imports anywhere in its body);
  2. the module's top-level imports of the same two forms;
  3. a module-level function of the same module.

  `from beads_orch.x import y` and `from beads_orch import x` resolve like their relative forms. `x.f(...)` resolves to `x.f` when `x` is a module alias from those imports and `x.f` is a node. Local assignments that shadow an imported name are ignored (over-approximation).
- **Unresolved calls are ignored**: methods on objects (`a.f(a)`), subscripted tables (`KINDS[...]`, `hooks.STRATEGIES[...]`), `getattr`, builtins and the standard library. That is the guard's known blind spot. Today, dispatch through a table happens only inside `loop.run`, which is a forbidden target in itself.

**Check.** A breadth-first search from each handler gives the shortest path to each forbidden target that it reaches. The failure message is `<handler> reaches <target>: <a> -> <b> -> … -> <target>` (node names), with one line per offending handler and target.

**Test location.** `tests/unit/test_short_commands.py` (new) holds one test, `test_req_short_commands_guard`, parametrized with two cases. The graph builder `call_graph(root: Path, package: str) -> dict[str, set[str]]` and `paths_to(graph: dict[str, set[str]], start: str, targets: frozenset[str]) -> dict[str, list[str]]` are module-level helpers in that test file, not in `beads_orch`.

- `real`: the handlers from `build_parser()` minus the two exempt ones reach no target. The case also asserts that `cli.cmd_run` reaches `loop.run`, so a graph that resolves nothing fails.
- `synthetic`: under `tmp_path`, write a package `pkg` with `cli.py`, `helper.py` and `gitops.py`. `cli.cmd_x` calls `helper.h()` through `from . import helper`. `helper.h` has a local `from .gitops import do_merge as m` and calls `m()`, and `gitops.do_merge` is defined. The case asserts that `paths_to` reports `["cli.cmd_x", "helper.h", "gitops.do_merge"]`. This proves an indirect path, a module alias, a local import and an `as` alias in one fixture.

The guard lands after task 3.1, because today's `cmd_approve` reaches `do_merge`.

### 2. `orch approve` records an approval bound to a tip (design Decision 2)

**State.** `approvals` is added to `state._DICT_SECTIONS` (after `pipeline_requests`). Its key is `config.key(db, tid)`, which gives `"<db>:<id>"`. Its value is exactly `{"by": str, "at": str, "tip": str}`:

- `by` is `getpass.getuser()` through `flow.one_line(..., 64)`, `"unknown"` when that raises (any `Exception`) or is empty;
- `at` is `datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")`;
- `tip` is a full object id matching `state.OID_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")` (fullmatch).

**Readers (in `state.py`):**

```python
OID_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def valid_approval(e: object) -> bool:
    """A dict with exactly the str keys by, at, tip and tip matching OID_RE (ADR-0030)."""


def approval_of(s: dict, db: str, tid: str) -> dict | None:
    """The valid `approvals` entry of db:tid, else None; never raises."""
```

**Tip (in `gitops.py`):**

```python
def approval_branch(db: str, tid: str, i: dict, s: dict) -> str:
    """The branch an approval of tid binds to: the integration branch of a change epic
    (change_epic), else the ticket's branch (tickets entry "branch", else branch_name(i))."""


def approval_tip(db: str, tid: str, i: dict, s: dict) -> str | None:
    """_head(str(ref_dir(db)), f"refs/heads/{approval_branch(...)}^{{commit}}") when it
    fullmatches state.OID_RE, else None."""
```

Both functions are read-only. They never call `tstate` and never create a `tickets` entry. For an epic, `change_epic` decides, so the epic of a change whose merge is not `pending` is a ticket like any other.

**`cmd_approve(a)`** no longer imports `preflight` and no longer calls `do_merge` or `route_merge_failure`. It runs these steps:

1. `s = load_state()`. For each id in order: `db = find_db(tid, s)` and `i = issue(db, tid) if db else {}`.
2. Without `ready-to-merge` in `labels(i)` (this includes an unknown id or repo), print `<tid>: not ready to merge, skipped.` and record nothing. A ticket with `needs-human` but without `ready-to-merge` is not a held merge: it is skipped the same way, and the label stays.
3. `tip = approval_tip(db, tid, i, s)`. When it is None, print `<tid>: cannot read the tip of <branch>, skipped.` (`<branch>` through `one_line(..., 200)`) and record nothing.
4. When `approval_of(s, db, tid)` exists with the same `tip`, print `<tid>: already approved by <by> at <at>; orch run merges it at its next pass.` (`by` and `at` through `one_line(..., 64)`) and keep the entry. Otherwise store the new entry, which replaces an entry with another tip or a malformed one, and note the id as approved. When `i` also has `needs-human`, note the id as held.
5. After the loop over the ids, call `save_state(s)` once if anything was stored.
6. Only then, for each held id, call `label_rm(db, tid, "needs-human")`. `label_rm` never raises (`check=False`). The approval is saved before the label goes, so a crash in between leaves an approval that the loop merges anyway, because the approved pass ignores a stale `needs-human` (Decision 3). The other order could leave a held ticket without `needs-human` and without an approval, which the loop might merge automatically under `false` or `"policy"`.
7. Print `<tid>: approved; orch run merges it at its next pass.` for each approved id, in input order. The exit code is always 0, as today.

No gate, merge, `git merge`, `preflight.shell_check` or `tickets` write happens. The only git call is the `rev-parse`. The command stays refused inside an agent run.

**Supersedes in part.** ADR-0024 and ADR-0026 say that a held unit or a pipeline-held proposal "merges with `orch approve`". From this ADR on, `orch approve` records the approval and `orch run` merges it (Decision 3). Every other sentence of those ADRs is unchanged, and so is ADR-0024's rule on who must approve.

### 3. The loop merges approved units and consumes the approval (design Decision 3)

**Merge kind.** `do_merge` and `_merge_change` gain one keyword-only parameter:

```python
def do_merge(db, tid, s, target=None, *, decided: str | None = None, approved: bool = False): ...
def _merge_change(
    db, tid, s, epic_issue, k, rec, decided: str | None = None, approved: bool = False
): ...
```

`approved=True` requires `decided` (`ValueError` otherwise) and changes exactly one return value. Where a head is checked against `accepted` (`pinned not in accepted` in `do_merge`, `head not in accepted` in `_merge_change`), the function returns `(False, "<branch> moved after the approval; run orch approve again.", "approval-moved")` instead of `"moved"`. The REQ-130 automatic policy path passes `approved=False`, so it keeps `"moved"` and `<branch> moved after the approval decision; it is decided again.`. The other `"moved"` returns (a twice-moved target, an integration sync `retry`, `changed while the merge gate ran`) stay `"moved"` for both. `MERGE_WAIT_KINDS = frozenset({"moved", "change", "approval-moved"})`, so `route_merge_failure` keeps `ready-to-merge` and returns `"waiting"`.

**Re-binding after a base sync.** A merge that waits after `ensure_base` (or `sync_integration`) merged the base into the approved branch leaves the branch on orch's own merge commit M on top of the tip. The next pass would see M, which is not the stored tip, and void the approval. To prevent that, `gitops` gets:

```python
def rebound_tip(db: str, tid: str, i: dict, s: dict, tip: str) -> str:
    """The current approval_tip when it equals tip or is orch's own base merge on tip
    (_base_merge_on(str(ref_dir(db)), head, {tip}, base) with base = base_of(db) for a
    change epic, else ticket_base(db, i, s)); otherwise tip unchanged. Never raises."""
```

**Pass.** `_merge_pending_ready(s)` gets a first loop per repo. For each `db in all_dbs()`, it runs this before the existing loop over that repo:

1. `rows = [x for x in open_issues(db) if has_label(db, x, "ready-to-merge")]` (open issues only, so closed tickets drop out). The same list is reused by the existing loop.
2. **Clean-up.** For every key of `s.get("approvals")` (a dict; anything else is replaced by `{}` with the log line `approvals: malformed section; cleared`) that starts with `f"{db}:"`:
   - an entry that is not `valid_approval` is removed with `<id>: approval removed, malformed entry`;
   - an entry whose id is not in `rows` (closed, or no longer `ready-to-merge`) is removed with `<id>: approval removed, no longer ready to merge`.

   `<id>` goes through `one_line(..., 80)`. A key without `:`, or whose repo is not in `all_dbs()`, is removed with `approvals: removed entry <key> (unknown repo)`, once per pass, before the repos are walked.
3. **Approved merges.** For each `x` in `rows` with `e = approval_of(s, db, x["id"])`:
   - skip it (entry kept) when `held_change(db, tid, s) is not None`, a member or the epic of a change in conflict or blocked (the existing skip);
   - otherwise call `ok, why, kind = do_merge(db, tid, s, ticket_base(db, x, s), decided=e["tip"], approved=True)`. `do_merge` uses `base_of(db)` itself for a change epic. This happens whatever `approval.mode(db)`, the policy decision, `approval.forced` (pipeline hold) or a `needs-human` label say. Add `tid` to a local set `tried`.
4. The existing loop skips every id in `tried`, so a unit gets at most one merge gate per pass.

**Outcomes:**

| Result | Approval | Loop action |
|---|---|---|
| `ok` | removed | log `<tid>: merged into <db>/<target> (approved by <by>). Push when you are ready.`, where `<target>` is `base_of(db)` for an epic, else the target passed, and `<by>` goes through `one_line(..., 64)` |
| `route_merge_failure(...) == "waiting"`, kind `approval-moved` | removed | log `<tid>: approval void, the branch moved after the approval; run orch approve again.`, then `notify("<tid> (<db>): approval void, the branch moved after the approval; run orch approve again.", "Approval void")`. Because the entry is gone, the notification fires once |
| `"waiting"`, any other kind | kept, `tip` set to `rebound_tip(db, tid, x, s, e["tip"])` | retried at the next pass. `route_merge_failure` already logs `merge waits (<kind>)` |
| `"held"` | removed | log `<tid>: approval removed, merge held; run orch approve again after the fix` |
| `"sent back"` | removed | log `<tid>: approval removed, sent back` |

A `ValueError` from `do_merge` (target not movable) propagates as it does today in this function. The approval stays, and the same error repeats at the next pass.

`save_state(s)` runs after `_merge_pending_ready` as today. The `approvals` section is merged per entry, so an `orch approve` of another unit during the pass is kept. An `orch approve` of the same unit with a new tip during the pass loses to the loop's removal ("s wins", logged). The human sees the missing approval in `orch status` and approves again.

**Change epic.** Its approval is found under `<db>:<epic>`, with the tip of the integration branch (Decision 2). `_merge_change` compares that tip, or orch's own base merge on it, with the head of the detached worktree.

### 4. Manual provider pause (design Decision 4)

**Command.** `orch pause <provider> [--for DURATION | --until TIME] [--reason TEXT]`, handler `cli.cmd_pause(a) -> int`.

**Parser.** `x = sub.add_parser("pause", help="pause one provider, or with --all every new ticket, until orch unpause or the given end")`, then:

- `x.add_argument("provider", nargs="?", help="a provider of a configured tool")`;
- `x.add_argument("--all", action="store_true", dest="all_", help="hold every new ticket and agent run; merges continue")`;
- a mutually exclusive group with `--for` (`dest="for_"`, `metavar="DURATION"`, help `<n>m, <n>h or <n>d`) and `--until` (`metavar="TIME"`, help `HH:MM or YYYY-MM-DDTHH:MM, local time`). Giving both is an argparse error, exit 2;
- `--reason` (`metavar="TEXT"`, default `""`);
- `x.set_defaults(f=cmd_pause, pause_usage=x.format_usage())`.

`"pause"` is added to `REFUSED_IN_AGENT_RUN`.

**Time grammar** (in `state.py`, next to `PAUSE_HORIZON`):

```python
def pause_end(for_: str | None, until: str | None, now: datetime) -> datetime | None:
    """The aware UTC end of a pause from --for or --until, None for neither; ValueError
    with the user message otherwise (ADR-0030 Decision 4). `now` is aware UTC."""
```

- `--for` must fullmatch `([1-9][0-9]{0,4})([mhd])`. The end is `now + timedelta(minutes|hours|days=n)`. Otherwise the message is `--for must be <n>m, <n>h or <n>d with n >= 1, got <v!r>`, so `0h`, `2`, `1.5h` and `-1d` fail.
- `--until HH:MM` must fullmatch `([01][0-9]|2[0-3]):([0-5][0-9])`. The end is the next local wall-clock time with that hour and minute: build `datetime.combine(local_today, time(h, m))` naive, then `.astimezone()` (system local zone, DST-aware). When the result is `<= now`, take the next local day the same way.
- `--until YYYY-MM-DDTHH:MM` must fullmatch `[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}`. It goes through `datetime.strptime(v, "%Y-%m-%dT%H:%M").astimezone()`. Any other `--until` gives `--until must be HH:MM or YYYY-MM-DDTHH:MM (local time), got <v!r>`, and so does a `strptime` `ValueError`.
- The result is converted with `.astimezone(UTC)`. An end `<= now` gives `the end <YYYY-MM-DD HH:MM> (local) is in the past`. An end `> now + PAUSE_HORIZON` gives `the end <YYYY-MM-DD HH:MM> (local) is beyond the pause horizon of 8 days`.

**Reason** (in `state.py`):

```python
def clean_reason(text: object) -> str:
    """str(text) without characters of Unicode category C*, stripped, cut to 200; "" for None."""
```

It is applied when the reason is stored and again whenever it is shown, because `state.json` can be edited by hand.

**Steps of `cmd_pause` for a provider:**

1. Validate the arguments. With both `provider` and `--all`, print `orch pause: give a provider or --all, not both` to stderr and exit 2. With neither, write `a.pause_usage` to stderr and exit 2.
2. Check the provider: `providers = sorted({strategies.provider_of(t) for t in C.tools})`. An unknown provider prints `orch pause: unknown provider <one_line(p, 80)!r>; configured providers: <", ".join(providers) or "none">` and exits 1 with no state change.
3. `now = datetime.now(UTC)` and `end = state.pause_end(a.for_, a.until, now)`. On `ValueError`, print `orch pause: <message>` to stderr and exit 1 with no state change.
4. `s = load_state()`. Then `s.setdefault("paused", {})[provider]` (a non-dict section is replaced by `{}`) is set to `{"cls": "manual", "until": end.isoformat() if end else None, "detail": clean_reason(a.reason), "by": <user as in Decision 2>, "since": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "step": 0, "notified": True, "expired": False}`. This replaces an entry of any class. Then `save_state(s)`.
5. Print `paused <provider> until <when>` and return 0. `<when>` is `orch unpause` for no end, `HH:MM` when the local date of the end is today, else `YYYY-MM-DD HH:MM`. This refines the design's `HH:MM`, so that a `--for 2d` does not print a time that reads like today.

No notification, no `provider_paused` event and no attempt are counted when a manual pause starts.

**`pause_entries`.** For an entry with `cls == "manual"` whose raw `until` is `None` (JSON `null`), `until` stays None and is not logged as malformed, and `active = not expired` (with `expired = raw.get("expired") is True`). Every other entry without a valid `until` stays expired and logged as today. Each normalised entry gains `by` and `since` (the raw value when it is a `str`, else `""`).

**Open-ended entries in readers.** `until` can now be None for an active entry, so every reader that formats it handles None:

- `loop._until_text(None)` returns `"orch unpause"`;
- `cli._pipeline_lines` uses `loop._until_text`;
- `cmd_status` (Decision 6);
- `_expire_pauses` already skips `until is None`;
- the `paused` completion already keeps `until is None`.

**`handle_unavailable`.** Right after the provider check, `old = pause_entries(s, now).get(provider)` and `manual = old is not None and old["cls"] == "manual" and old["active"]`. Then:

- `cls` is not quota or network: pop the provider entry on `has_result` only when `not manual`, and return False;
- quota or network with `manual`: `set_status(db, tid, "open")`, log `<tid>: <cls> <provider> during a manual pause — <detail>`, and return True. The entry is unchanged, there is no notification and no `provider_paused` event, and no attempt is counted (as for any pause);
- otherwise the behaviour is unchanged. An expired manual entry is replaced like any other.

**Expiry.** An entry with an end is ended by `_expire_pauses` as today: it gets `expired = True`, the log line `<provider> available again`, and `emit("provider_resumed", provider=p, cls="manual")`.

### 5. Dispatch pause (design Decision 5)

**Field.** The top-level state field `dispatch_pause = {"by": str, "since": str, "until": str | None, "reason": str}`. It is written by `orch pause --all` (steps 1, 3 and 4 of Decision 4, with `s["dispatch_pause"] = {...}` replacing an earlier value, and output `dispatch paused until <when>`). It is removed only by `orch unpause` without an argument.

**Reader** (in `state.py`):

```python
def dispatch_pause(s: dict, now: datetime) -> dict | None:
    """{"by", "since", "until": aware datetime | None, "reason", "active": bool} for a
    well-formed s["dispatch_pause"], else None; never raises (ADR-0030 Decision 5)."""
```

The field is well formed when it is a dict, `by`, `since` and `reason` are `str`, `since` parses with `datetime.fromisoformat` to an aware time, and `until` is None or parses to an aware time that is not beyond `now + PAUSE_HORIZON`. `active` is `until is None or until > now`. A present but malformed field returns None and logs `state: malformed dispatch_pause; treated as absent` once per process (key `"dispatch_pause"` in `state._MALFORMED`). The loop does not remove a malformed or expired field. An expired one is inert and is overwritten by the next `orch pause --all`, or removed by `orch unpause`. If the loop removed it on expiry (the proposal's "removed on expiry"), that would race a concurrent `orch pause --all` under the per-key "s wins" merge of `save_state` and could drop the new pause.

**Loop.** In `loop.run`, right after `_expire_pauses`, `dp = state.dispatch_pause(s, now)` and `held = dp is not None and dp["active"]`. The once memory is the module global `loop._DISPATCH_HELD: bool = False`, next to `_WIP`:

- `held and not _DISPATCH_HELD`: log `dispatch paused by <by> until <when>` + (`: <reason>` when non-empty), with `<when>` as in Decision 4 and the fields through `one_line`/`clean_reason`. Then set `_DISPATCH_HELD = True`;
- `not held and _DISPATCH_HELD`: log `dispatch resumed`, then set `_DISPATCH_HELD = False`.

A re-exec of `orch run` (`restart-self`) starts with `False`, so it logs the active pause again once.

While `held`:

- `next_ticket(..., *, held: bool = False)` returns `(None, None, None)` before reading anything. `loop.run` passes `held=held`. So no ticket starts: no agent run, and no agentless kind such as `delegate` or `openspec-archive`. With `--once` the loop then ends after the pass. Otherwise it sleeps `poll_s` as when nothing is ready;
- `_summarize_waiting(s, stop, halt=None, *, held: bool = False)` returns at once (no approval summary run), and `loop.run` passes `held=held`;
- these steps continue unchanged: `sync_work_packages`, `specs.sync_specs`, `check_changes`, `_prune_expedited`, `_merge_pending_ready` with its merge gates, approved merges included, `_gate_debt`, `_rank_triggers` (it only creates a ticket), `pipeline.tick` (it runs no agent; the tickets it creates wait in `next_ticket`), `notify_human_tasks` and `_expire_pauses`;
- a ticket already running when the pause is set finishes. The pause holds only new starts.

`orch status` computes its dispatchable lines with `dispatchable(..., quiet=True)` as today, and adds the dispatch line (Decision 6).

**Bare command.** `orch pause` without a provider and without `--all` exits 2 with the usage (Decision 4, step 1).

*Amendment 2026-11-06:* amended by [ADR-0138](0138-admission-manager.md) Decision 7: beside the dispatch pause there is a drain (`orch drain [--reason TEXT]`, `orch undrain`, state field `drain`), which starts no new work but finishes started work; `orch pause --all` keeps its meaning and holds more, and `orch unpause` does not end a drain. The dispatch pause and the schedule holds are answered by `AdmissionManager.hold` (ADR-0138 Decision 1), with the same effect as described here.

### 6. Unpause, status, pending and completion (design Decision 6)

**`cmd_unpause(a) -> int`:**

- With a provider: when it is in `s["paused"]`, delete the entry and print one line. The line is `unpaused <p> (manual, set by <by>)` for class `manual`, `unpaused <p> (<cls>)` for another non-empty `str` class, and `unpaused <p>` otherwise. `<p>`, `<cls>` and `<by>` go through `one_line(..., 64)`. `dispatch_pause` is not touched.
- Without an argument: the same for every entry in `s["paused"]` in sorted order, and then, when `"dispatch_pause" in s` (any value), `s.pop("dispatch_pause")` and print `dispatch resumed (set by <by>)` for a well-formed field, or `dispatch resumed` otherwise.
- When nothing was ended: print `nothing paused`.
- Always `save_state(s)` and return 0. The command remains refused inside an agent run.

**`orch status`:**

- The `Paused providers:` block keeps its line for other classes. For class `manual` the line is `  <p>  manual  until <YYYY-MM-DD HH:MM> (local)|until orch unpause  set by <by> since <since>` followed by `  <reason>` when the reason is non-empty. `<since>` is shown as stored, through `one_line(..., 32)`, and `<reason>` through `clean_reason`.
- When `dispatch_pause(s, now)` is active, a line before `Tools:` reads `Dispatch paused by <by> since <since> until <when>` followed by `: <reason>` when non-empty. `<when>` is `<YYYY-MM-DD HH:MM> (local)` or `orch unpause`.
- In `_inflight_lines`, below `Ready to merge: …`, each ticket with `approval_of(...)` gets `     <id>: approved by <by> at <at>, merges at the next pass of orch run`.
- In `_changes_lines`, an epic that is `ready` and has an approval shows `approved by <by> at <at>, merges at the next pass of orch run` instead of `waiting for approval → orch approve <epic>`.

**`orch pending`.** Below each row with an approval (before the decision and summary lines) it prints `   approved by <by> at <at>, merges at the next pass of orch run`.

**Completion.** `COMPLETE_KINDS[("pause", "provider")] = "providers"`. In `_complete_values`, the kind `"providers"` returns `_complete_clean(sorted({strategies.provider_of(t) for t in C.tools}))`. That reads only `orch.toml`, prints nothing on missing data and evaluates nothing.

**Help.** The `approve` help becomes `record approvals; orch run merges the approved tickets`. The `unpause` help becomes `end a provider pause early; without a provider, every pause and the dispatch pause`.

### Invariants (design "Invariants")

- **Branches move only through `merge_into`:** unchanged. The merge code is the same `do_merge`, now called only from `orch run`, and no checkout outside orch's own is merged into.
- **Approval rules:** unchanged. Under `require_approval = true` a base-branch merge still needs `orch approve`. The approval is now bound to a tip, which is stricter than today: a commit after the approval voids it.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** there is no new event. `provider_resumed` keeps its guard and gains only the `cls` value `manual`.
- **Untrusted data:** the reason text is human input. It is cleaned and cut before it is stored and before it is shown. No field of `approvals`, `paused` or `dispatch_pause` becomes a command or an argument. The `tip` is checked against `OID_RE` before `do_merge` compares it, and `do_merge` only compares it with heads it reads itself.

### Non-goals

- Waking a sleeping `orch run` from another process: an approval or a pause takes effect at the next pass (`poll_s`).
- Withdrawing an approval by command (`orch unapprove`).
- Changing what `orch doctor` checks.
- `orch-remote` (`beads-orch-4bz`) and parallel dispatch (`beads-orch-dxl`).
- A runtime guard inside `do_merge`.

## Rejected alternatives

- **A runtime guard** (Decision 1): an environment flag that makes `do_merge` refuse outside the loop. It finds a violation only on the code path a test happens to run, and it adds a check to the merge itself.
- **A time limit per command in the tests** (Decision 1). Tests never assert wall-clock time (ADR-0020).
- **A Beads label `approved`** (Decision 2). Every agent with `bd` access can label its own ticket, so the label would let an agent approve its own merge. The state file is outside every worktree.
- **A field in the `tickets` entry** (Decision 2). The loop writes that entry in the same pass, and `save_state` keeps only one writer's version of an entry.
- **Removing `needs-human` before saving** (Decision 2, this ADR). A crash in between would leave a held merge without a hold and without an approval.
- **Merging approved units after the other merges** (Decision 3). The human explicitly asked for these, and the order inside one pass changes no result.
- **Merging without a tip check** (Decision 3). An agent commit after the approval would be merged under the human's approval, the same reason as REQ-130 for automatic merges.
- **Reusing the kind `moved` and telling the cases apart by the message** (Decision 3, this ADR). Message text is not a contract, and the policy path must keep re-deciding on `moved`.
- **An automatic pause that replaces a manual one when it ends later** (Decision 4). The human's decision would silently change class and end, and the manual pause already blocks the provider.
- **Pausing every configured provider for `--all`** (Decision 5). It mixes a host decision with provider state, does not stop agentless kinds, and `orch unpause <provider>` would end a part of it.
- **A bare `orch pause` that holds everything** (Decision 5). A typo or a forgotten argument would stop all work, and `--all` makes the wide effect explicit.
- **The loop removes an expired `dispatch_pause`** (Decision 5, this ADR). It races a concurrent `orch pause --all` under the per-key merge.
- **A separate `orch resume`** (Decision 6). The user asked for `orch unpause` as the one counterpart.

## Consequences and risks

- **An approval takes effect up to `poll_s` later, and only while `orch run` runs.** `orch approve` says so in every line it prints.
- **About 100 e2e call sites change.** They need one `orch run --once` after `orch approve` (task 3.3). No new e2e test is added for it.
- **A forged `approvals` entry** in `state.json` would let a merge go ahead. Writing that file needs the user's own account (the accepted R-35 class), and the entry is bound to a tip, so it cannot cover a later agent commit. A malformed entry counts as absent and is removed.
- **An approval can be lost to a race.** When `orch approve` re-approves the same unit with a new tip while the loop removes the old entry in the same pass, the loop's removal wins (logged). Likewise, an `orch pause <p>` racing the loop's expiry write to the same `paused` entry can be undone. Both windows are inside one pass. `orch status` shows the result, and the command can be repeated.
- **An open-ended manual pause or dispatch pause can be forgotten.** `orch status` lists it with who set it, and the loop logs the dispatch pause once at start, at each start of a pause and after a restart.
- **An older `orch run`** ignores `approvals` and `dispatch_pause`. It treats a `manual` entry with `until = null` as expired and logs it once as malformed. Approvals recorded by a newer `orch approve` therefore do nothing under an older loop.
- **Guard blind spot:** calls through tables, methods or `getattr` are not followed (Decision 1). A command that reached a merge only that way would pass the guard. Review keeps such dispatch inside `loop.run`.
- **No new runtime dependency** (ADR-0004): `getpass`, `re`, `unicodedata` and `datetime` only.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket):
  - `approvals` is a trusted store as strong as `state.json`, bound to a tip. A malformed entry is absent, and `tip` is pattern-checked.
  - The reason text is human input. It is stored and shown only after `clean_reason`, and every other displayed field goes through `one_line`.
  - `orch approve` runs one `git rev-parse` with an argument list. The ref is built from orch's own branch name in state or from `branch_name`, prefixed `refs/heads/`, so it cannot be read as an option.
  - `orch pause` touches only state. It is refused inside an agent run, so an agent cannot pause or unpause its own workspace.

## Implementation guidance

Work packages map to `openspec/changes/short-commands/tasks.md` (2.1–7.1).

These tickets are `security-sensitive`:

- 3.1: a git subprocess and a Beads label write in `orch approve`, and the trusted `approvals` store;
- 3.2: the merge path, `do_merge`'s accepted-head check, the new kind;
- 4.1: `kinds.handle_unavailable`, which reads the agent run's failure metadata, and the refusal inside an agent run.

2.1, 2.2, 3.3, 4.2, 4.3, 5.1, 5.2, 6.1 and 7.1 are not.

| File | Change (task) |
|---|---|
| `tests/unit/test_short_commands.py` (new) | `call_graph`, `paths_to`, `test_req_short_commands_guard[real|synthetic]` (2.1) |
| `src/beads_orch/state.py` | `"approvals"` in `_DICT_SECTIONS`, `OID_RE`, `valid_approval`, `approval_of` (3.1); `pause_end`, `clean_reason`, the `manual`/`until = null` rule and `by`/`since` in `pause_entries` (4.1); `dispatch_pause` (4.2) |
| `src/beads_orch/gitops.py` | `approval_branch`, `approval_tip` (3.1); `approved=` in `do_merge` and `_merge_change`, `"approval-moved"` in `MERGE_WAIT_KINDS`, `rebound_tip` (3.2) |
| `src/beads_orch/cli.py` | `cmd_approve` per Decision 2, `approve` help (3.1, 5.2); `cmd_pause`, the `pause` parser, `"pause"` in `REFUSED_IN_AGENT_RUN` (4.1, 4.2); `cmd_unpause` (4.3); `cmd_status`, `_inflight_lines`, `_changes_lines`, `_pipeline_lines`, `cmd_pending` (5.1); `COMPLETE_KINDS`, `_complete_values("providers")`, `unpause` help (5.2) |
| `src/beads_orch/loop.py` | the approved pass and outcomes in `_merge_pending_ready` (3.2); `_until_text(None)` (4.1); `_DISPATCH_HELD`, the dispatch log lines, `held=` in `next_ticket` and `_summarize_waiting` and in `run` (4.2) |
| `src/beads_orch/kinds.py` | the manual rule in `handle_unavailable` (4.1) |
| `tests/e2e/*` | every `orch approve` call that expects a merge is followed by one `orch run --once` (3.3) |
| `tests/fakes/agent`, `tests/fakes/bd` | no change: no prompt's first line changes and no new `bd` subcommand is used (`label remove` exists) |
| `src/beads_orch/templates/orch.toml`, `orch-workspace.toml` | the `integration_branches` comment becomes `merged once by orch run after orch approve <epic>`; the `require_approval` comment becomes `true = stop at ready-to-merge until orch approve records an approval; orch run then merges it` (6.1) |
| `docs/extending.md` | lines 30, 143, 325, 371, 418, 437, 665 and 698 where they say `orch approve` merges; the `provider_resumed` row gains `cls` `manual`; `orch pause` next to `orch unpause` (6.1) |
| `docs/architecture.md` | the flow diagram edge `orch approve` → merge goes through the loop; the Approval row (`cli.cmd_approve` records, `_merge_pending_ready` merges); the `preflight.py` row and the dependency paragraph drop "reused by `cmd_approve`"; the State table gains `approvals`, `dispatch_pause` and the `manual` class; a short-command rule paragraph with the `orch doctor` exception; no new Modules row (6.1) |
| `docs/security/threat-model.md` | `approvals` as a trusted store bound to a tip, R-35, the reason text (security-arch ticket) |
| `README.md`, `changelog.d/+approve-records.changed.md`, `changelog.d/+manual-pause.added.md` | (6.1) |

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_short_commands.py` (new) | the guard on the real handlers and the synthetic indirect path (2.1) |
| integration | `tests/integration/test_doctor_gate_live.py` | the existing `--gate` test also asserts that the state file bytes, `git for-each-ref refs/heads` and the fake `bd` call log show no write (2.2) |
| integration | `tests/integration/test_approve_records.py` (new) | one parametrized test: a ready ticket gets an entry with user, time and a 40-hex tip, nothing is merged and no gate runs; not ready; missing branch; repeat with the same tip; held merge (`needs-human` removed after the save); an epic binds to the integration branch tip (3.1) |
| integration | `tests/integration/test_approval_merge.py` (new) | one parametrized test on `_merge_pending_ready`: merged under `require_approval = true` (entry removed, log names the approver); a moved target (entry kept and re-bound); an agent commit after the approval (not merged, entry removed, one notification); a gate failure (sent back, entry removed); a malformed entry (removed, nothing merged); an approved proposal under a pipeline hold (merged) (3.2) |
| integration | `tests/integration/test_req_approval_head.py`, `test_approval_merge_head.py` | the existing REQ-130 policy tests pass unchanged; only an assertion of `moved` for a human-approved branch becomes `approval-moved` (3.2) |
| e2e | existing files that call `orch approve` | pass with one `orch run --once` after it (3.3) |
| unit | `tests/unit/test_state.py` | one parametrized test of `pause_end` (`90m`, `2h`, `1d`, `HH:MM` today and tomorrow, ISO local, past, beyond the horizon, `0h`, garbage) and one of `pause_entries` (a manual open-ended entry is active and not logged; a non-manual entry without `until` is still expired) (4.1) |
| integration | `tests/integration/test_manual_pause.py` (new) | `orch pause`: an unknown provider (exit 1, state unchanged), a reason with control characters, the refusal inside an agent run, `--for` together with `--until` (exit 2); `handle_unavailable`: quota during a manual pause keeps the entry, and a readable result does not remove it (4.1); `orch pause --all` with a ready ticket and an approved `ready-to-merge` ticket, where one `orch run --once` merges the approved one, starts nothing and logs `dispatch paused`, and after `orch unpause` the next pass starts the ready ticket and logs `dispatch resumed`; a bare `orch pause` exits 2 (4.2) |
| e2e | `tests/e2e/test_req_unpause.py` | the existing unpause test gains a manual entry and the dispatch pause, and asserts the printed lines (4.3) |
| integration | `tests/integration/test_req_status_text.py`, `test_approval_show.py` | the existing status and pending tests gain an approval, a manual pause and a dispatch pause (5.1) |
| unit, integration | `tests/unit/test_cli_help.py`, `tests/integration/test_completion.py` | the help texts of `pause` and `approve`; the completion case for `orch pause ` (5.2) |

**Error paths:**

- `orch approve`: an unknown id, a missing label or an unreadable tip prints a skip line and records nothing; exit 0.
- `orch pause`: an unknown provider or a bad, past or too-far end exits 1 with no state change; both options, both a provider and `--all`, or neither exits 2.
- Loop: a malformed approval or one that is no longer ready is removed with a log line; a malformed `dispatch_pause` counts as absent and is logged once; `do_merge` errors propagate as today.
- `handle_unavailable` and `pause_entries` never raise on odd state.

## Migration

1. **Every workspace:** nothing to migrate. No `orch.toml` key and no result-file field changes. The new state fields appear only when the new commands write them.
2. **Behaviour change:** after `orch approve`, the merge happens in `orch run` at its next pass. Scripts that waited for `orch approve` to merge must wait for the loop. The supervisor script of this workspace must look for the merge in the loop's console. Approvals given while `orch run` is stopped take effect when it starts.
3. **Plugins:** no change. A `provider_resumed` handler may now see `cls == "manual"`.
4. **Rollback:** remove `approvals` and `dispatch_pause` from `state.json`. An older `orch run` ignores them, and treats a `manual` entry with `until = null` as expired (logged once as malformed). Approvals that were not yet merged must be given again with the old `orch approve`.
5. **This repo:** no `orch.toml` change. The workflow follow-up is in `tasks.md`.
6. Not BREAKING for `orch.toml` or result files: one new command, the changed behaviour of `orch approve`, two state fields, a pause class with two fields and one merge kind; no new key, result field, event, kind or module.
