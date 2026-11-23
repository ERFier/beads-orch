# Extending orch

There are four levels, from configuration only to code. Pick the lowest that does the job.

## Global configuration (`[general]`)

`orch.toml` has a `[general]` section with workspace-wide settings. The keys most
commonly tuned are shown below.

| Key | Default | Description |
|---|---|---|
| `max_attempts` | `2` | Agent attempts before a ticket is escalated or closed |
| `max_review_rounds` | `2` | Review iterations before a ticket is sent to needs-human |
| `timeout_s` | `3600` | Per-agent subprocess timeout, in seconds |
| `poll_s` | `30` | Polling interval between dispatcher loop iterations, in seconds |
| `security_review_role` | `"security-review"` | Role used for security reviews |
| `max_replans` | `1` | Completed replans allowed per ticket before the next replan escalation goes to `needs-human` instead of spawning another replan |
| `max_sendbacks` | `3` | Send-backs allowed per ticket for red or timed-out merge gates; the next one goes to `needs-human` instead |
| `max_conflict_sendbacks` | `3` | Base-conflict send-backs allowed per ticket (base merge into the branch after a run, before a review, or in the merge's base sync); the next one goes to `needs-human` with `conflict send-back limit reached: <reason>` |
| `question_wait_minutes` | `60` | Minutes after which an open question for an answer agent (`opus`, `system`) is logged once as waiting; `0` switches it off |
| `wip_limit` | `2` | New work (stage 4 of the dispatch order) starts only while the tickets that carry `awaiting-review` or `ready-to-merge` plus the running new work plus the gates waiting for capacity behind the first gate of their target branch (ADR-0138) are below this number; while one such gate wait counts, tickets of an already started change are held as well; `0` switches the limit off. Ranking tickets (role kind `rank`) are never held or counted |
| `journal` | `true` | Append each agent run and gate to `<data_dir>/runs.jsonl`; `false` switches writing off, console lines stay |
| `gate_shell` | `["bash", "-lc"]` | Argument list that runs the acceptance gate; the gate script is appended as the last argument |

`max_replans` is optional. At the default of 1, a ticket gets one replan; if the
replan also fails and a second replan escalation would fire, it becomes
`needs-human` instead. Set a higher value to allow more automated recovery cycles.
This key is backwards compatible: workspaces without it behave as if `max_replans = 1`.

`max_sendbacks` is optional (ADR-0018). orch *sends a ticket back* to its implementer when
the work was accepted once and then fails on the base: a failed or timed-out merge gate at
`orch run` after an approval counts here. Base conflicts count against `max_conflict_sendbacks`
instead. Each send-back counts. At the default of 3, send-backs 1, 2 and 3 happen; the
fourth is not sent but labelled `needs-human` with `send-back limit reached: <reason>`. The
counter is not reset by escalation or by a replan; a human release (removing `needs-human`) resets
it only when it reached its limit (ADR-0157). The value must be an integer ≥ 1;
anything else (`0`, `"3"`, `true`) stops every `orch` command with exit 2 naming the key (on
reload the previous configuration is kept). There is no "unbounded" value, only a higher limit.
This key is backwards compatible: workspaces without it behave as if `max_sendbacks = 3`.

`max_conflict_sendbacks` is optional (ADR-0157). It bounds the base-conflict send-backs of the same
ticket, counted in their own counter `conflict_sendbacks`. The fourth one at the default is not sent
but labelled `needs-human` with `conflict send-back limit reached: <reason>`. A human release
(removing `needs-human`) sets it to 0 when it reached the limit, as it does for `max_sendbacks`;
replans and escalations reset nothing. The value must be an integer ≥ 1, checked like
`max_sendbacks`. This key is backwards compatible: workspaces without it behave as if
`max_conflict_sendbacks = 3`.

`wip_limit` is optional (ADR-0021). The value must be an integer ≥ 0; anything else (`-1`, `1.5`,
`"2"`, `true`) stops every `orch` command with exit 2 naming the key (on reload the previous
configuration is kept). This key is backwards compatible: workspaces without it behave as if
`wip_limit = 2`. The limit never holds reviews, answers, rework, in-flight, expedited or ranking tickets; expedited new work still counts. Since ADR-0110 running new work counts too: raise `wip_limit` by one to keep the old headroom.

`journal` is optional (ADR-0022). The value must be a boolean; anything else (`"yes"`, `1`) stops
every `orch` command with exit 2 naming the key (on reload the previous configuration is kept).
This key is backwards compatible: workspaces without it behave as if `journal = true`. With
`journal = false` nothing is written and neither `transcript` nor `usage` of a strategy is called;
the console lines stay. You may delete or move `runs.jsonl` at any time; orch creates it again.

`gate_shell` is optional. Its first element is a bare name (looked up on `PATH`) or an
absolute path; a relative path with a directory part is not accepted. When `gate_setup`
is used the shell must be POSIX-compatible. An invalid value stops every `orch` command
with exit 2 (on reload the previous configuration is kept). Preflight resolves and probes
the shell and logs `preflight: gate shell is <resolved>`.
Gate processes, including `gate_setup`, get fixed `COLUMNS=200` and `LINES=50` so width-dependent
output does not depend on the terminal orch runs in.

## Container engine (`[containers]`, ADR-0083)

Without a `[containers]` table orch never starts an engine program. With it, `adapters/containers.py` (the only module that does) reaches one engine for the workspace: `orch doctor` checks it (`container-engine`), `orch run` removes orch's leftover objects at start, and every agent run is bracketed by a snapshot and a sweep.

```toml
[containers]
engine = "podman"              # "podman" or "docker"
endpoint = ""                  # "", "unix://...", "ssh://user@host", "tcp://host:2376"; or { secret = "..." }
compose = ["podman-compose"]   # argument list; ["docker", "compose"] for docker
# tls_dir = "/path/certs"      # ca.pem, cert.pem, key.pem; required for tcp://
# allow_rootful = false
# agent_objects = "remove"     # or "report"
```

| Key | Default | Meaning |
|---|---|---|
| `engine` | required (no default) | `podman` or `docker`; a present `[containers]` table must select one explicitly |
| `endpoint` | `""` | empty (the engine's own default), `unix://`, `ssh://` or `tcp://`; a secret reference is allowed ([Secret keys](#secret-keys-adr-0035)). Other schemes are refused |
| `compose` | `["podman-compose"]` (`["docker", "compose"]` for `docker`) | the compose program as a non-empty argument list, never a string |
| `tls_dir` | unset | directory with `ca.pem`, `cert.pem`, `key.pem`; used only for `tcp://` |
| `allow_rootful` | `false` | permit a rootful local engine |
| `agent_objects` | `"remove"` | `remove` or `report`, see the sweep below |

A wrong type, an unknown key or an unknown value is a configuration error naming `containers.<key>`.

### Variants and their trade-offs

| Variant | Recognised by | Trade-off |
|---|---|---|
| `rootless-local` | no endpoint or `unix://`, and `info` reports rootless | the default and the supported case (rootless Podman); no root on the host |
| `remote` | `ssh://`, or `tcp://` with `engine = "docker"` and `tls_dir` | no host paths exist on the engine's side; needs a reachable host |
| `rootful-local` | no endpoint or `unix://`, and `info` does not report rootless | only with `allow_rootful = true`, and doctor warns: Docker-outside-of-Docker (socket mount) gives every agent of the operator's uid root on the host; Docker-in-Docker is the same when the user reaches its socket |
| `refused` | `tcp://` without `tls_dir`, `tcp://` with Podman, any other scheme | never used; doctor fails |

Leases and the start clean-up run only for the first three; for `refused` they log the variant and do nothing.

### The lease API

`containers.lease(repo, compose_path, base_rev, name, keep_volumes=False)` is a context manager for a compose project that later features (such as gate services) use. It takes no configuration argument: it uses the loaded workspace configuration. Its rules:

- **Base revision only.** The compose file is the output of `git show <base_rev>:<compose_path>`, and `base_rev` must be a commit of the repo's base branch. A worktree or agent branch is never read.
- **No bind mounts.** A container with a bind mount (the engine socket included), `Privileged`, added devices or capabilities, or host network, PID or IPC mode refuses the lease. Use named volumes.
- **Test data** enters through named volumes filled by init containers or `<engine> cp`, which is the caller's job.
- **No builds.** Only the one compose file is written, so `build:` has no context and fails; use images.
- **Named and torn down.** The project is `orch-<workspace id>-<repo>-<name>`; every object is found by its compose project label. Teardown runs on exit, exception, interrupt and timeout (`down`, with `-v` unless `keep_volumes`, then the labelled leftovers).

### Start clean-up and agent sweep

At `orch run` start (also `--once`), once the instance lock is held, orch removes every container, pod, volume and network whose compose project label starts with `orch-<workspace id>-`: what a crash or reboot left behind. A failing clean-up is logged and the loop starts.

Removing the engine variables from an agent's environment does not stop it from running `podman`. So orch lists the engine's containers, pods, volumes and networks before each agent run and, afterwards, handles every new object that no open lease owns: with `agent_objects = "remove"` it removes them and records `Removed <n> engine object(s) the agent run left` in the ticket's history; with `"report"` it only logs and records `Found <n> ...`. The sweep compares ids, not times, so it also catches objects a human creates on the same engine during the run. **Set `agent_objects = "report"` where the engine is shared with interactive use.**

## Per-run temp dirs (`[workspace] temp_root`, ADR-0042)

Every gate run (attempt, merge and release gates, each rerun, pipeline `command:` steps, the
`orch doctor --gate` probe) and every agent run gets its own empty directory, and its process
gets that directory's `tmp/` child as `TMPDIR`, `TEMP` and `TMP`. orch's own gate files
(`ORCH_GATE_STATUS`, `ORCH_GATE_CHANGED`, `ORCH_GATE_REPORT`) live next to it. The directory is
removed after the run, also when the run is killed at `timeout_s`, so a pytest basetemp or a
tool cache never outlives its gate. Directories that a killed orch left are removed at the next
`orch run` start, and `orch doctor` shows the root's entries and size (check `temp`).

| Key | Default | Description |
|---|---|---|
| `temp_root` | `".orch-tmp"` | Directory of the per-run temp dirs, relative to `[workspace] root` like `worktree_root` and `snapshot_root` |

`temp_root` is optional and backwards compatible: without it, orch uses `<root>/.orch-tmp`.
Keep it outside every worktree and every repo checkout: a gate's tree id (gate reuse) includes
every untracked file of its worktree. At startup orch removes the run dirs in it
(`<gate|agent|files|index>-<pid>-<16 hex>`) whose orch process is gone, keeps run dirs of a
running orch and keeps (and logs) every entry with another name. A `temp_root` that is not a
non-empty string, or that equals or contains `[workspace] root`, the system repo,
`worktree_root`, `snapshot_root`, `data_dir`, a repo or the system temp dir (for example `"/tmp"`
or `"."`), stops every `orch` command with exit 2 naming the key (on reload the previous
configuration is kept). Give every workspace its own directory.
Gate commands and `gate_setup` need no change; a gate command or a test that hard-codes `/tmp`
still writes there. An agent tool with its own sandbox must allow writes to `$TMPDIR`.

## Gate setup (`[repos.<db>] gate_setup`)

`gate_setup` is an optional per-repo key: shell lines that run before every gate
command of that repo, both the attempt gate and the merge gate. Setup and gate command
run in the same shell, so a virtualenv activation or an `export` applies to the gate.

```toml
[repos.my-app]
test_command = "pytest"
gate_setup   = ". .venv/bin/activate"
```

- **A failing setup holds the ticket.** It goes to `needs-human` without counting an
  attempt, with the cause `gate setup failed (exit N)`. Fix the environment, then
  release the ticket.
- **POSIX shell required.** `gate_setup` needs a POSIX-compatible gate shell (bash,
  dash, sh, zsh).
- **Do not call `exit` in the setup.** An `exit 0` would end the shell and pass the
  gate without running the gate command.
- **Do not use `ORCH_GATE_STATUS`.** orch sets it when `gate_setup` or
  `attempt_check_command` is set, to report a setup failure (`setup`) or a failing attempt
  check (`check`).

Migration: upgrade orch first, then, optionally, move environment setup out of
`test_command` into `gate_setup`. Older orch versions ignore the key, so do not move the
setup before every machine that runs the workspace has upgraded.

## Gate stages, reuse and reruns (`attempt_check_command`, `attempt_test_command`, `reuse_gate_results`, `gate_rerun`)

Four optional per-repo keys run static checks before attempt gates and make the acceptance gate cheaper without weakening it.

```toml
[repos.my-app]
test_command          = "ruff check . && ruff format --check . && pytest"
attempt_check_command = "ruff check . && ruff format --check ."
attempt_test_command  = "pytest -m 'not e2e'"
reuse_gate_results   = true
gate_rerun           = "ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none"
```

**`attempt_check_command`** (string, default `""`). Before every attempt gate command—the
ticket's gate command (metadata `test`), else `attempt_test_command`, else `test_command`—orch runs this check
after `gate_setup` in the same gate shell process. The command recorded in logs, the journal, `$GATE_RESULT` and the fingerprint is `<check> && <command>`. A failing check reports
`Attempt check failed (<check>). Reproduce with: <check>.` and its output tail; it counts as
a failed attempt and is never rerun. If the check cannot run (exit 127), the failure is
classified as `env`. Merge, release and rerun gates do not run this check. Once this key is
set, drop the same checks from `attempt_test_command`. Older orch versions ignore the key.

**`fix_command`** (string, default `""`). Runs in the ticket's worktree after `gate_setup`
through the gate shell, after a `done` or defect result and before orch's commit, so its
changes (formatting, generated files) are part of the commit the attempt gate tests. A failure
is logged as `<ticket>: fix command failed (<cause>)` and never fails the run. It is not a
gate: it is not reused and not journaled as one. It uses `[general] timeout_s`. See
[The fix command](guide/how/fix-command.md) and ADR-0160.

**`attempt_test_command`** (string, default `""`). The attempt gate runs the ticket's
gate command, else `attempt_test_command`, else `test_command`. The merge gate never uses
it: it runs `test_command` (the gate command only when `test_command` is empty), or
`integration_test_command` for a ticket merge into a change's integration branch (see
[Gate scopes, changed paths and reports](#gate-scopes-changed-paths-and-reports)). Use it
for a faster subset of the suite at attempts.

**`reuse_gate_results`** (boolean, default `true`). orch remembers the last green gate of
each ticket. A gate whose worktree tree id (`git add -A` + `git write-tree`) and
fingerprint (SHA-256 of `[*gate_shell, gate_setup, command]`, plus the scope name for every scope but `full`; see [Gate scopes](#gate-scopes)) match that green gate, which
passed without a rerun, is skipped, at an attempt or at merge. Each skip is logged as
`<tid>: gate skipped, passed on <commit> with the same tree and command`. The tree id covers
tracked and untracked, non-ignored files. It does not cover the venv, installed tools, the
network or git-ignored files. Set `reuse_gate_results = false` where those change between
two gates of one ticket; every gate then runs.

**`gate_rerun`** (string, default `""`). After a failure that is a `code` failure, not a
timeout and not a setup failure, orch runs `gate_setup` + `gate_rerun` once in the same
worktree.

- A pass counts as passed: no attempt is counted and nothing is sent back. orch logs
  `<tid>: gate flaky: <test ids or "names not found"> (<command>)`, emits the `gate_flaky` hook
  event and appends the failure to one open backlog ticket, `Flaky tests in the <db> gate`
  (created when absent).
- A failure reports both output tails.
- Recommended value for pytest repos:
  `ruff check . && ruff format --check . && python -m pytest -q --lf --lfnf=none`
- **Do not use a bare `pytest --lf`.** When nothing was recorded it runs the whole suite
  (default `--lfnf=all`) and skips the lint step, so a lint failure would "pass on rerun".
  `--lfnf=none` selects nothing in that case, and pytest then exits 5, a failure.
- `gate_rerun` follows every failing gate command: the gate command, `attempt_test_command`
  and `test_command`. It must therefore repeat every non-test step those commands contain
  (linters, scripts), or a failure in such a step could pass on rerun.

## Integration branches (`[repos.<db>] integration_branches`)

`integration_branches` is an optional per-repo key (boolean, default `false`; ADR-0019). With it, the tickets of a change planned from a spec folder do not reach the base branch one by one: they build up on one integration branch, and the whole change is merged into the base branch once.

```toml
[repos.my-app]
require_approval     = true
integration_branches = true   # one feature/<change> branch per planned change, one change merge
```

What it does:

- **One branch per change.** Before the first ticket of the change gets a worktree, orch creates `<feature prefix>/<folder name>` (for example `feature/add-login` for `openspec/changes/add-login`; the prefix is `[general] branch_prefixes.feature`, default `feature`) from the base branch. orch never checks it out in your main checkout. A folder name that gives no valid branch name, or an existing branch of that name that orch did not create, puts `needs-human` on the change's epic; remove the label after renaming the folder or the branch. If the name is still unusable then, the change uses the base branch.
- **The ticket's base.** Every ticket of the change (also the archive ticket, replan sub-tickets and late children) starts from the integration branch, is kept up to date with it and merges into it. `$BASE` in its prompts names the integration branch.
- **No approval per ticket.** A reviewed ticket merges into the integration branch after the full merge gate, even with `require_approval = true`.
- **Following the base.** orch merges the base branch into the integration branch before each new ticket worktree, each ticket merge and the change merge, in a temporary worktree of its own. While a merge into the integration branch is running, the new ticket skips its base sync and logs `<tid>: <branch> is merging; base merge left to its merges`. A conflict holds the whole change: the epic gets `needs-human` with the conflicting paths, and no ticket of the change is dispatched or merged. Merge the base branch into the integration branch by hand and commit there; orch continues by itself once the integration branch contains the base. To let an agent do it, set `integration_conflict_role` (below).
- **The change merge.** When the archive ticket is closed (OpenSpec; for Spec Kit when every ticket is closed), the epic becomes the merge unit. With `require_approval = true` it gets `ready-to-merge`; `orch approve <epic>` records approval, and `orch run` merges it at its next pass. Otherwise it merges at once. orch runs the full merge gate on the integration branch, merges it into the base branch with one merge commit, deletes the integration branch and closes the epic with `Change merged into <base>`. A failed gate sends nothing back: the epic keeps `ready-to-merge` and gets `needs-human`.
- **Status.** `orch status` shows a `Changes:` block with each open change, its branch and whether it has open tickets, waits for approval or is held.

Compatibility:

- **Default `false`.** Without the key every ticket starts from and merges into the base branch as before. A non-boolean value stops every `orch` command with exit 2 naming the key (on reload the previous configuration is kept).
- **The record decides, not the key.** The key applies only to changes planned after it is set (a finished folder planned again counts as new). A change already in progress when you turn it on stays on the base branch. Turning it off keeps a running change on its integration branch until its change merge.
- **Rollback.** Older versions ignore the new state fields. An open integration branch then stays a normal branch with its merged tickets closed: merge it by hand (`git merge --no-ff feature/<change>` on the base branch) and close the epic.

Independent of this key, every merge (also without it) is built without a working copy: a main checkout on another branch no longer holds a merge, and a checkout that has the target branch checked out is fast-forwarded when clean and holds the merge when it has tracked changes (see [architecture](architecture.md#merging-without-a-working-copy)).

### Resolving base conflicts with an agent (`integration_conflict_role`)

`integration_conflict_role` is an optional per-repo key (string, default `""`; ADR-0038). With a role name, a base conflict on an integration branch is not a stop for you: orch creates one ticket `Merge <base> into <change branch>` below the epic with that role. The agent finishes the merge, a review checks it, and it enters the integration branch by the normal ticket merge. The key does not need `integration_branches = true`: a change already on an integration branch keeps agent resolution after you turn `integration_branches` off.

```toml
[repos.my-app]
integration_branches      = true
integration_conflict_role = "merge-resolver"

[roles.merge-resolver]
kind          = "work"
prompt        = "merge-resolver.md"   # bundled
tools         = ["claude-sonnet"]
review_role   = "review"
escalate_to   = "impl-complex"
```

- **Checked at load.** The value must name a `[roles.*]` of kind `work`, the repo's `level`, a non-empty `review_role` and `run_tests` not `false`. Otherwise every `orch` command stops with exit 2 (on reload the previous configuration is kept). The review is always required. A `security-sensitive` ticket goes to `security_review_role`, but orch does not add that label itself.
- **What the agent does.** Its branch starts from the integration branch, and the base branch is merged in with the conflict left in progress, like a base conflict of any ticket (ADR-0018). It edits the files, runs `git add` and does not commit; orch concludes the merge. The bundled prompt `merge-resolver.md` (role marker `**merge resolver**`) says so. Use your own prompt only if it keeps that contract.
- **Hard cases are questions.** When both sides change behaviour incompatibly, the agent asks with `orch ask`: `--answerer opus` when specs, ADRs or decisions settle it, `--answerer human` for a product decision.
- **Bounds.** The `[general]` keys `max_attempts`, `max_sendbacks` and `max_review_rounds` and the role's `escalate_to` apply, with `run_tests` and the merge gates as for any ticket. They end in `needs-human` on the resolution ticket, not on the epic. orch adds no new bound.
- **Review.** The reviewer gets a `## Merge resolution` section: git's automatic merge as a tree, the command `git diff <tree> HEAD`, and the paths as `Conflicted:` and `Beyond the conflict:`. Paths beyond the conflict are logged.
- **Hold.** Only the resolution ticket, its review and a question that blocks the resolution ticket run. The other tickets of the change stay held, and the change merge waits. `orch status` shows `held — base conflict in <paths>; resolving in <ticket>`.
- **Fallback to you.** If the ticket cannot be created, or you close it without a merge, the epic gets `needs-human` with the usual hand-merge text and no second ticket is created for that conflict. If you merge by hand while the ticket is open, orch closes it as not needed.
- **Existing holds.** A conflict already held when you set the key stays with you until it is merged by hand.
- **Rollback.** Remove the key. Close an open resolution ticket by hand; the hold goes back to the hand merge. Older versions ignore `conflict_ticket` and keep an open resolution ticket as an ordinary member of a held change.

## Gate scopes, changed paths and reports

Four optional per-repo keys and three gate variables make the merge gate cheaper inside a change, measure what the suite costs, and ask for that cost to be paid down (ADR-0028).

```toml
[repos.my-app]
test_command             = "ruff check . && pytest"
integration_branches     = true
integration_test_command = "ruff check . && pytest -m 'not e2e'"   # ticket merges into an integration branch
gate_target_s            = 300      # file a gate-debt candidate when the median full merge gate exceeds 300 s
gate_target_window       = 10       # number of full merge gates in that median
```

| Key | Type, default | Meaning |
|---|---|---|
| `integration_test_command` | string, default `test_command` | the gate of a ticket merge into a change's integration branch; missing or empty means `test_command` |
| `gate_target_s` | integer ≥ 1, unset = off | turns the gate-debt detector on for this repo; its finding is a P1 candidate with a target, diagnosis and scope (ADR-0166) |
| `gate_target_window` | integer ≥ 1, default `10` | how many full merge gates the median covers |
| `gate_debt_role` | role name, optional | ignored since ADR-0166: the gate-debt candidate has no role. The key is still accepted, and `orch doctor` warns when a repo sets it |

A wrong type or value stops every `orch` command with exit 2 and a message naming the repo and the key, for example `orch.toml: [repos.my-app] gate_target_s must be an integer >= 1, got 0`; on reload the previous configuration is kept. `orch doctor --gate` probes `integration_test_command` like the other gate commands.

### Gate scopes

Every gate has one scope:

| Scope | Gates | Command |
|---|---|---|
| `attempt` | every attempt gate and its rerun | unchanged: the gate command, else `attempt_test_command`, else `test_command` |
| `integration` | a ticket merge into a change's integration branch | `integration_test_command`, else `test_command` |
| `standalone` | a ticket merge into the base branch that belongs to no change (not a mini change, bug batch or resolution), when `standalone_test_command` is set | `standalone_test_command` |
| `full` | a ticket merge into the base branch (when no standalone command applies), the change merge, the base gate and the release gate | `test_command` |

For the merge scopes the ticket's gate command is used only when the scope's command and `test_command` are empty, as before. orch derives the scope from the merge target it computed from its own state; ticket text, labels and result fields never select a scope. A standalone merge reaches the base branch with a `standalone` pass, not a `full` one; the base gate below checks the base after every few of them. Every other change to the base branch has passed a `full` gate.

A passed `standalone` gate is reused only by a later `standalone` gate of the same tree and command (ADR-0175).

**Standalone merges and the base gate (ADR-0175).** Two optional per-repo keys:

```toml
[repos.my-app]
standalone_test_command = "pytest -m 'not e2e'"   # ticket merges into the base branch; unset = off
base_gate_every         = 10                       # full base gate after this many standalone merges
```

| Key | Type, default | Meaning |
|---|---|---|
| `standalone_test_command` | string, unset = off | the gate of a ticket merge into the base branch that belongs to no change (scope `standalone`); unset keeps every such merge on `full` and counts nothing |
| `base_gate_every` | integer ≥ 1, default `10` | read only with `standalone_test_command`: after this many standalone merges the loop runs the base gate |

The base gate runs `test_command` with scope `full` in a detached worktree of the base tip that orch owns, after the merge pass, like a merge gate. Its `ORCH_GATE_CHANGED` holds the paths changed since the last full gate, whatever its outcome (`*` when there is none). A code failure after the rerun, or a timeout, files one priority 1 bug labelled `base-gate`; an environment failure files nothing. It moves no branch, pushes nothing and holds no merge. The count, the bug and the journal stage `base` are described in [Gate selection](guide/how/gate-selection.md).

Reuse holds only within a scope: the reuse fingerprint of every scope except `full` carries the scope name, so a pass is reused only by a later gate of the same scope, the same tree and the same command. A `full` gate (the full merge gate, the change merge, the release and the base gate) reuses only a `full` record. An attempt pass is reused only by a later attempt gate (ADR-0180), so it never stands in for a full merge gate, even when both commands are equal. A passed integration gate is likewise never reused by a later full gate. The fingerprint of `full` is unchanged, so earlier `full` records stay valid; an attempt record written before this change keeps the old value and is still reused by an attempt gate. `gate_rerun` follows a failed gate in every scope.

### Gate variables and files

orch passes data to the gate command through environment variables that name files. Nothing is substituted into the command string, and the gate shell's arguments are the same with and without the files.

| Gate | `ORCH_GATE_SCOPE` | `ORCH_GATE_CHANGED` | `ORCH_GATE_REPORT` |
|---|---|---|---|
| attempt, and its rerun | `attempt` | yes | no |
| ticket merge | `integration`, `standalone` or `full` | yes | yes |
| ticket merge rerun | as the merge | yes (the same file) | no |
| change merge | `full` | yes | yes |
| change merge rerun | `full` | yes (the same file) | no |
| base gate (ADR-0175) | `full` | yes | yes |
| release | `full` | yes (empty) | yes |
| `orch doctor --gate` probe, pipeline `command:` step | none | none | none |

**`ORCH_GATE_CHANGED`** names a temporary file (mode 0600, in the system temporary directory, never inside the worktree) with the paths the merge changes:

- **Attempt gate:** the output of `git diff --name-only -z --no-renames --no-ext-diff refs/heads/<target> HEAD --` in the gate's worktree. This is a two-tree diff of the target branch against the attempt's `HEAD`, with no merge base and no merge of the target first. The target is the ticket's integration branch (of a change member), else the base branch. When the target has advanced past the attempt's base, the paths include the target's own changes, so a selector should not assume they are only the attempt's.
- **Ticket and change merge:** the output of `git diff --name-only -z --no-renames --no-ext-diff refs/heads/<target>...HEAD --` in the gate's worktree, after the target was merged into it (a three-dot diff against the merge base). For the change merge that is the integration branch against the base branch.
- **Base gate:** the paths changed since the commit of the last full gate, whatever its outcome, in the detached base-tip worktree; `*` when there is none.
- **Format:** each path followed by one NUL byte, as git's `-z` writes it, encoded as UTF-8. Paths are relative to the repo root. A rename shows as the deleted and the added path.
- **`*`:** when orch cannot tell (the diff fails, or the caller knows no target), the file holds the single entry `*` (the bytes `*\0`). A selector must then select everything.
- **Empty at release:** the release gate gets an empty file. A selector that sees no entries should run the whole suite.

The entries of the changed-paths file are names chosen by agent-written code. A gate command MUST read them NUL-separated, pass them to a tool after `--`, and never `eval` them or expand them unquoted. A name such as `$(touch pwned).py`, `-rf`, or one with a space or newline is a valid entry. For example, in bash:

```bash
mapfile -d '' -t changed < "$ORCH_GATE_CHANGED"
[ "${changed[0]:-*}" = "*" ] && changed=()   # empty or "*": select everything
my-selector -- "${changed[@]}"
```

**`ORCH_GATE_REPORT`** names an empty temporary directory, also outside the worktree. A gate command may write JUnit XML files into it, for example `pytest --junitxml="$ORCH_GATE_REPORT/unit.xml"`; two runs in one command need two file names. orch reads it after the first run only, never after a rerun, and summarises it into the journal. **A report never changes a gate's result:** the result is the exit status alone. Limits:

- only regular files directly in the directory whose name ends in `.xml`, no symlinks, sorted by name; at most 16 files of at most 8 MiB each;
- a file is skipped when it contains a NUL byte, is not UTF-8 (a BOM is allowed; an XML declaration naming another encoding is refused), contains `<!DOCTYPE`, or does not parse (any parser error skips the whole file);
- only `testcase` elements are read, with their attributes `name`, `classname`, `file` and `time` and their child elements `failure`, `error` and `skipped`; a `time` that is missing, not a number or negative counts as 0;
- every stored string has its control and line-separator characters removed and is cut to 300 characters.

A problem is logged once, as `<tid>: gate report: <problem>`, built from fixed words and counts only: `no JUnit files`, or `read <n> of <m> files (<k> skipped: <reasons>)` with the reasons `count`, `size`, `type`, `encoding`, `doctype` and `parse`.

orch removes both after the gate, after a pass, a failure, a timeout or an exception; a failed removal is logged (`gate changed-paths file not removed: …`, `gate report directory not removed: …`). If orch cannot create them, the gate fails as `env` (`gate data files not created: <error>`) without running the command. `ORCH_GATE_STATUS` keeps its meaning (see [Gate setup](#gate-setup-reposdb-gate_setup)).

### Gate phase markers (`ORCH_GATE_PHASES`)

Every local gate run gets `ORCH_GATE_PHASES`, the path of an empty file outside the worktree. A gate appends `begin <name>` lines (and optionally `end <name> <rc>`); orch stamps each line with its own clock, so `orch metrics` can show where gate time goes. An open phase ends at the next `begin` or at the end of the gate. Names match `[A-Za-z0-9_.:/-]{1,80}`, `rc` is 0 to 255; orch reads at most 64 KiB and 50 phases, ignores other lines and non-regular files, and a phase never changes the gate's result. With `gate_setup` or `attempt_check_command` set, orch writes the phases `setup` and `check` itself.

Guard every write so the command also works where the variable is unset (CI, a developer machine). A POSIX shell helper:

```bash
p() { [ -z "$ORCH_GATE_PHASES" ] || printf 'begin %s\n' "$1" >> "$ORCH_GATE_PHASES"; }
```

```bash
# Python
p() { [ -z "$ORCH_GATE_PHASES" ] || printf 'begin %s\n' "$1" >> "$ORCH_GATE_PHASES"; }; p ruff && ruff check . && p mypy && mypy && p pytest && pytest
# Go
p() { [ -z "$ORCH_GATE_PHASES" ] || printf 'begin %s\n' "$1" >> "$ORCH_GATE_PHASES"; }; p vet && go vet ./... && p test && go test ./...
# TypeScript
p() { [ -z "$ORCH_GATE_PHASES" ] || printf 'begin %s\n' "$1" >> "$ORCH_GATE_PHASES"; }; p tsc && npx tsc --noEmit && p vitest && npx vitest run
```

**Hang check.** A local gate whose process group uses less than 1 % of one CPU for `[general] gate_hang_idle_s` seconds (default 600; 0 turns the check off; otherwise 60 to 86 400), after it ran `gate_hang_factor` times (default 2; 1 to 100) its usual duration, or at any time when there is no estimate yet, is stopped like a timeout. Its journal line keeps outcome `timeout` and adds `hang`; `idle_max_s` records the longest quiet stretch. Both keys are class `exec`, so a machine layer can set them for a slow host. The check needs `/proc` and applies to local backends only. A gate that legitimately waits quietly for longer than `gate_hang_idle_s` needs a larger value or `0`.

### Gates in other languages

orch itself is language-neutral: `test_command` and a ticket's gate command are any command that runs in the gate shell. `orch init` suggests one for pytest, Go, Vitest, Cargo and Maven. This section shows how to give such a gate the JUnit report of [Gate variables and files](#gate-variables-and-files) and how to run only the affected tests. Each option below was checked against the runner's documentation for the version named next to it; check the option again when you upgrade the runner.

**JUnit reports.** Every recipe writes the report only where `ORCH_GATE_REPORT` is set, so the same command works in an attempt gate, on a developer machine and in CI, where the variable is unset. Each guard uses `${ORCH_GATE_REPORT:+…}`, `-n "${ORCH_GATE_REPORT:-}"` or `-z "${ORCH_GATE_REPORT:-}"`. Use one file name per run; a second run in the same command needs a second name.

```bash
# pytest (checked against pytest 9.2: --junitxml)
pytest ${ORCH_GATE_REPORT:+--junitxml="$ORCH_GATE_REPORT/pytest.xml"}

# Go with gotestsum (checked against gotestsum 1.12: --junitfile, go test arguments after --)
gotestsum ${ORCH_GATE_REPORT:+--junitfile "$ORCH_GATE_REPORT/go.xml"} -- ./...

# Vitest (checked against Vitest 3: the junit reporter and --outputFile.junit)
npx vitest run ${ORCH_GATE_REPORT:+--reporter=default --reporter=junit --outputFile.junit="$ORCH_GATE_REPORT/vitest.xml"}

# Jest with jest-junit (checked against Jest 30 and jest-junit 16: JEST_JUNIT_OUTPUT_DIR, default file junit.xml)
env ${ORCH_GATE_REPORT:+JEST_JUNIT_OUTPUT_DIR="$ORCH_GATE_REPORT"} npx jest ${ORCH_GATE_REPORT:+--reporters=default --reporters=jest-junit}

# Rust with cargo nextest (checked against cargo-nextest 0.9; needs a profile, see below)
cargo nextest run --profile orch; s=$?; [ -z "${ORCH_GATE_REPORT:-}" ] || cp target/nextest/orch/junit.xml "$ORCH_GATE_REPORT/nextest.xml"; exit $s

# Java with Maven Surefire (checked against Surefire 3.5: target/surefire-reports/TEST-*.xml)
mvn -B test; s=$?; [ -z "${ORCH_GATE_REPORT:-}" ] || cp target/surefire-reports/TEST-*.xml "$ORCH_GATE_REPORT"/; exit $s

# Java or Kotlin with Gradle (checked against Gradle 8: build/test-results/test/TEST-*.xml)
./gradlew test; s=$?; [ -z "${ORCH_GATE_REPORT:-}" ] || cp build/test-results/test/TEST-*.xml "$ORCH_GATE_REPORT"/; exit $s
```

For cargo-nextest, add the profile to `.config/nextest.toml`. nextest writes the file under `target/nextest/orch/`, which is why the recipe copies it:

```toml
[profile.orch.junit]
path = "junit.xml"
```

The copying recipes keep the exit status of the test run in `s`, so a failing test fails the gate and a missing report never does. Surefire and Gradle write one file per test class and orch reads at most 16 files (see the limits in [Gate variables and files](#gate-variables-and-files)); a project with more test classes gets a partial report and the problem `read 16 of <m> files (<k> skipped: count)` in the log. Merge the files into one before the copy if you need all of them.

**What needs the report.** `orch metrics --tests`, the test budget's `est_s`, `added_tests` and `added_e2e` ([The test budget](#the-test-budget-adr-0029)) and the summary in the gate-debt candidate read the report. `orch doctor` warns when a test budget gets none. Without a report the gate works as before: its result is the exit status alone.

**Failing tests in findings.** The ids of failing tests in a finding come from pytest summary lines (`FAILED path::name`) only. For every other runner a finding carries the tail of the gate output.

**Affected tests.** A gate can use `ORCH_GATE_CHANGED` (see [Gate variables and files](#gate-variables-and-files)) to run only the tests that a change can affect. Read the file NUL-separated, pass the paths after `--`, never `eval` them; `*` or an empty file selects everything. Changed paths never enter the command string (ADR-0028).

```bash
# Go: the package directories of the changed .go files (checked against Go 1.24)
mapfile -d '' -t changed < "${ORCH_GATE_CHANGED:-/dev/null}"
pkgs=()
for f in "${changed[@]}"; do
  case "$f" in
    '*'|go.mod|go.sum) pkgs=(./...); break ;;
    *.go) pkgs+=("./$(dirname -- "$f")") ;;
  esac
done
[ "${#changed[@]}" -eq 0 ] && pkgs=(./...)
[ "${#pkgs[@]}" -eq 0 ] && exit 0   # no Go file changed
go test "${pkgs[@]}"
```

```bash
# Vitest: only the tests that import a changed file (checked against Vitest 3: vitest related)
mapfile -d '' -t changed < "${ORCH_GATE_CHANGED:-/dev/null}"
{ [ "${#changed[@]}" -eq 0 ] || [ "${changed[0]}" = "*" ]; } && exec npx vitest run
npx vitest related --run "${changed[@]/#/./}"   # "./" + path: no argument starts with "-"
```

Vitest differs from the other runners here: its command-line parser (cac) puts arguments after `--` into a separate list that `vitest related` does not read, so `vitest related --run -- <paths>` selects no tests and exits 0. The paths go as positional arguments instead, each prefixed `./` so none starts with `-`.

```bash
# Jest: only the tests related to a changed file (checked against Jest 30: --findRelatedTests)
mapfile -d '' -t changed < "${ORCH_GATE_CHANGED:-/dev/null}"
{ [ "${#changed[@]}" -eq 0 ] || [ "${changed[0]}" = "*" ]; } && exec npx jest
npx jest --findRelatedTests -- "${changed[@]}"
```

Go's test cache often makes the Go selection unnecessary: `go test ./...` re-runs only the packages whose inputs changed. Put a script like these in the repo and call it from `test_command`. For path classes, such as "documentation only, run no tests", use [`gate_rules`](#gate-rules-reposdbgate_rules-adr-0061) rather than a script. This repo's own `tests/affected.py` is an example of a selector for pytest; it is not shipped with orch.

### Journal fields `scope` and `tests`

Every gate line in the run journal gets the field `scope` (`attempt`, `integration`, `standalone` or `full`); a rerun line carries the scope of the gate it reruns, a reused line the scope of its gate. Lines written by an older orch have no `scope` and are read as `full` for stage `merge` and `release`, `attempt` for stage `attempt`, and the rerun stage's scope for stage `rerun`.

A merge or release gate whose report held at least one test case also gets the field `tests`:

```json
{
  "count": 4,
  "failed": 0,
  "skipped": 1,
  "seconds": 12.345,
  "slowest": [["tests/e2e/test_flow.py::test_a", 9.1]],
  "files": [["tests/e2e/test_flow.py", 9.1, 1]],
  "groups": [["tests/e2e", 9.1, 1]]
}
```

- `count`, `failed`, `skipped`: test cases over all read files (failed: a `failure` or `error` child; skipped: a `skipped` child and not failed); `seconds`: the sum of their times.
- `slowest`: up to 20 `[name, seconds]`, the name being `<file or classname>::<name>`.
- `files`: up to 30 `[file, seconds, count]`, the file being the `file` attribute, else `classname`.
- `groups`: up to 30 `[group, seconds, count]`: the first two segments of that source (split at `/`, `\` and `.`, after dropping a file suffix), so `tests/unit/test_x.py` and `tests.unit.test_x` both group as `tests/unit`; no segment gives `(none)`.
- Each list is sorted by seconds descending, then by name; numbers are rounded to 3 decimals.

### `orch metrics` and `orch metrics --tests`

`orch metrics` prints the table `scope` after `day`: per scope the number of gates (reruns and reused gates included), how many were reused, the total gate time and the median of the gates that ran. `--csv DIR` adds `metrics-scope.csv` (`scope,gates,reused,gate_s,median_s`).

`orch metrics --tests` prints, for the same journal and `--since` window and instead of the normal tables:

| Table | Rows | Columns |
|---|---|---|
| `tests` | the 20 tests with the highest mean time over the gates that reported them in `slowest` | `test`, `mean`, `max`, `gates` |
| `files` | the 20 files with the highest mean time | `file`, `mean`, `tests` (count of the latest gate), `gates` |
| `groups` | every group, by mean time | `group`, `mean`, `tests` (count of the latest gate), `gates` |
| `trend` | each change with passed full merge gates, in order of its first such gate | `change`, `gates`, `median`, `first` (local date) |

Without a gate line with `tests` in the window, the first three tables are replaced by `No gate in the window reported tests.`; the exit code is 0. With `--csv DIR`, `--tests` writes `metrics-tests.csv`, `metrics-files.csv`, `metrics-groups.csv` and `metrics-trend.csv` for the tables that have rows. Test names are printed on one line and cut, and CSV cells starting with `=`, `+`, `-` or `@` get a leading `'`.

### The gate-debt candidate

With `gate_target_s` set and the journal on, the debt pass checks each such repo after every merge pass (the detector `gate-debt`, see [Add a debt detector](#add-a-debt-detector-built-in-adr-0166)). It files a candidate when all of these hold:

1. the repo has at least `gate_target_window` passed full merge gates (stage `merge`, scope `full`, not reused) newer than the last debt filing for it (`debt["gate-debt"][<repo>]`);
2. the median duration of the last `gate_target_window` of them exceeds `gate_target_s`;
3. no open issue of the repo has the key `gate-debt:<repo>` or, for a ticket made before keys, the label `gate-debt` (whoever created it).

The candidate is `Reduce gate time of <repo>` (P1, task) with the labels `openspec-candidate` and `gate-debt`, and no `role:` label: orch never dispatches it, and ranking, proposal and planning size it (ADR-0166 Decision 3). Its description starts with the line `## Debt: gate-debt` and states the target and the measured median. It names the diagnosis to make first: the utilisation of the gates (CPU time per worker-second they had) and whether gates ran alone, so a scheduling or configuration cause is found before a test count. Its scope allows tier demotion across files, merging, demoting or removing tests while every spec scenario and requirement id stays covered at least once, and gate configuration changes. It asks for no full-gate run, because orch measures the gate after the merge (`orch metrics --tests`). It ends with the newest `tests` summary of the window and the phase medians as an indented JSON block, labelled as data, not instructions; without one it says that a gate command can write JUnit XML into `$ORCH_GATE_REPORT`. The description holds no gate command (a test name stays inside an escaped JSON string), so the candidate has no gate command. orch logs `<repo>: filed <tid> (gate-debt: …)` and writes the ticket and time to `debt["gate-debt"][<repo>]["-"]`, so the same gates never file a second candidate: after the candidate is closed, a new one needs `gate_target_window` new full merge gates first. Integration, attempt, rerun, release and reused gates never count.

A repo that still sets `gate_debt_role` gets the same candidate; the key is ignored and `orch doctor` warns (`gate_debt_role is ignored since the debt framework`). An open legacy gate-debt ticket, made with `role:<gate_debt_role>` before ADR-0166, is reused (its key is `gate-debt:<repo>` when it has one, otherwise its label), so no candidate is filed while it is open. The tester's and reviewer's `## Gate debt` modes stay for such a ticket, and a custom prompt for that mode should key on the same first line.

A failure (a failing `bd`, an unreadable journal, a malformed state entry) is logged as `<repo>: gate-debt check failed: …` and retried on the next pass; it never stops the loop and never skips another repo.

**Doctor.** The repo check `gate-target` warns when `gate_target_s` is set while `[general] journal = false` (the check then has no data) and otherwise reports `gate target <t> s over <w> gates` or `no gate target`. It never fails.

**Accepted limits.** An agent with `bd` access can keep the candidate from being filed by creating any open issue labelled `gate-debt`, or close the real one (R-135 in [security/risk-register.md](security/risk-register.md), accepted): the check is advice, not a guard. The JUnit summary in the candidate is agent-influenced text that the ranking and proposal agents read.

### The test budget (ADR-0029)

Three optional keys in `[repos.<db>]` measure the test cost of a change at its change merge:

| Key | Type, default | Meaning |
|---|---|---|
| `test_budget_s` | integer ≥ 1, unset = off | Maximum estimated increase in full-gate time, in seconds (`est_s`). |
| `test_budget_e2e` | integer ≥ 0, unset = off | Maximum increase in tests in the configured e2e group. `0` is valid. |
| `test_budget_e2e_group` | non-empty string, default `tests/e2e` | Group whose test-count increase is measured. |

Invalid values stop every `orch` command with exit 2. The exact messages are `orch.toml: [repos.<db>] test_budget_s must be an integer >= 1, got <v!r>`, `orch.toml: [repos.<db>] test_budget_e2e must be an integer >= 0, got <v!r>` and `orch.toml: [repos.<db>] test_budget_e2e_group must be a non-empty string, got <v!r>`. A reload with an error logs `config reload failed: <message>` and keeps the previous configuration.

After a successful change merge, orch compares the last passed full merge gate for the change (G) with the last passed full merge gate before its first gate (R). The result is stored in the change record as `test_budget`. From the JUnit group summaries, `est_s` estimates the added tests' gate time: for each group it multiplies the count difference (G minus R) by that group's seconds per test (from G when present, otherwise R), sums those values, and scales by G's duration divided by G's total group seconds. It is rounded to one decimal; without valid group seconds it is unknown. Removed tests contribute a negative estimate. `added_s` is the wall-time difference G minus R; it never counts toward `test_budget_s`.

`noise_s` describes variation in earlier passed full merge gates that started before the change's first gate. Orch uses up to the last ten such gates: with at least three, it is `round(2 × 1.4826 × MAD, 1)` for their durations; otherwise it is unknown. `est_s` and `noise_s` do not exist without JUnit reports in `$ORCH_GATE_REPORT`; both budgets need JUnit reports (including the e2e count budget). The time estimate and noise are informational measurements, and the check never holds or fails a change merge.

When `est_s > test_budget_s` or the added e2e count exceeds `test_budget_e2e`, orch records `Test budget exceeded: <est_s> s estimated gate time (budget <test_budget_s>), <added_e2e> e2e tests (budget <test_budget_e2e>); wall <added_s> s, noise <noise_s> s` on the epic. It files `Pay test debt of change <name>` (P2, task) with labels `openspec-candidate` and `test-debt`, and no `role:` label. The estimate must be known to exceed the configured time budget; `added_s` never triggers it. For an existing open test-debt candidate, orch appends `Change <name> (epic <tid>) also exceeded the test budget: <the epic note line>` and its JSON data block. The candidate text asks to merge, parametrize, demote or remove tests beyond one per behaviour while retaining coverage of every spec scenario and requirement id; it does not embed a gate command or ask the test-debt agent to run the full merge gate. Orch logs `<tid>: test budget <est_s> s estimated gate time, <added_e2e> e2e tests; wall <added_s> s, noise <noise_s> s`. If candidate-id lookup fails, it logs `<tid>: test budget: candidate ids unreadable, none skipped: <ExceptionType>: <message>` and continues with no ids skipped.

The `Candidates:` reader (`parse_candidates_line`, `_hand_written`, `change_candidates`, `change_candidate_ids`) skips the change's own candidate ids when choosing an open test-debt ticket. Therefore the `Test budget exceeded` note or measured note cannot land on a candidate that this change will close. When an own candidate is an open test-debt ticket, orch also adds this one-line epic note and JSON block: `Test debt measured: gate <R seconds> s (<R ticket>) -> <G seconds> s (<G ticket>), wall <added_s> s, noise <noise_s> s; tests <R count> -> <G count>; estimated <est_s> s`. It logs `<tid>: test debt measured for <ids>`. A lookup or note failure logs `<tid>: test budget check failed: …`; it never changes the merge result.

`orch metrics --tests` adds `noise_s` and `est_s` to the `budget` table, after `added_s`; `--csv DIR` writes `metrics-budget.csv` with header `change,gate_s,added_s,noise_s,est_s,added_tests,added_e2e`. The table uses journal history for the reference gate even when it falls before the `--since` window. Unknown values print as `-`. `orch doctor` registers the repo check `test-budget`: it returns `no test budget` when neither numeric budget is set; warns with `a test budget is set but [general] journal = false; the budget has no data` and/or `a test budget is set but integration_branches is not true; orch measures the budget only at a change merge` when those requirements are missing; once they hold, it warns when the newest full merge gate wrote no JUnit report (`the newest full merge gate wrote no JUnit report; the test budget has no test data`), or, before any full merge gate has passed, when no merge gate command names `ORCH_GATE_REPORT` (`no merge gate command names ORCH_GATE_REPORT; the test budget has no test data`); otherwise it reports `test budget <test_budget_s> s, <test_budget_e2e> e2e tests in <group>` (`-` for an unset key). It never fails.

**Accepted limits.** R-138 is now on `est_s`: wall-time noise no longer files a candidate, but a report can still shape counts; slowdowns to existing tests without added tests are not caught by `est_s`, and group means hide a single very slow test. R-139 remains accepted: an agent can suppress a new candidate by creating any open issue labelled `test-debt`; the result then goes into that issue's notes. R-154 remains accepted: a reviewed proposal may steer the candidate choice by naming an unrelated test-debt ticket, which is skipped and can lead to another candidate. The budget is advice for ranking and human review, not a merge guard.

### Migration

Nothing to migrate: without the new keys every gate runs the same command as before; the only differences are the new gate variables and the journal field `scope`. To opt in, set `integration_test_command` in a repo with `integration_branches = true`, let the gate command write JUnit XML into `$ORCH_GATE_REPORT`, and set `gate_target_s` with the journal on. Rollback: remove the keys. Older versions ignore them, the journal fields `scope` and `tests` and the state section `gate_debt`.

**Test budget (ADR-0034 migration):**

1. **Every workspace:** nothing to migrate. Earlier change records keep their old `test_budget` shape; the `budget` table computes `est_s` and `noise_s` from journal history for old changes too.
2. **Opt in:** set `test_budget_s` and/or `test_budget_e2e` (and `test_budget_e2e_group` when e2e tests live elsewhere) in a repo with `integration_branches = true` and the journal on. Both budgets need JUnit XML reports in `$ORCH_GATE_REPORT`; `test_budget_s` is now compared with `est_s`, so review its value with `orch metrics --tests` after release.
3. **Plugins:** no change is needed; `journal.test_tables` adds keyword parameters with defaults.
4. **Rollback:** remove the keys. Older versions ignore unknown repo keys and the `test_budget` record field; an open `test-debt` candidate stays an ordinary candidate.
5. **This repo:** its workflow follow-up sets `test_budget_s = 30` and `test_budget_e2e = 5` in `[repos.beads-orch]`.
6. The change is not BREAKING for `orch.toml` or result files: it adds optional repo keys, one record field, one label, one metrics table and one doctor check, with no result-file field.

### Debt checks and the architecture review (ADR-0164)

A debt detector files its ticket once and then waits for the next signal, so the architecture review (spec `openspec/changes/architecture-review`) counts the signal, not the ticket. The one filing path of the debt framework (`app/debt.file_findings`, ADR-0166 Decision 8) calls `app.archreview.request_review(db, reason)` right after it creates a new ticket, with the detector's name as the reason, and never when it reuses an open one. The call records the request `debt:<reason>` in the repo's `architecture_review` entry of `state.json`; it does nothing when the review is off for the repo, it never raises, and a failure is logged and never stops the check. The built-in detectors use the reasons `gate-debt` (gate-debt ticket), `test-debt` (test-debt candidate, the test budget) and `flaky-debt` (flaky-debt ticket). A new detector follows the same rule and picks its own reason, a short kebab-case slug.

## Gate rules (`[[repos.<db>.gate_rules]]`, ADR-0061)

A gate rule chooses the gate command by the paths a gate's diff changes. A change that touches only documentation can run the documentation build instead of the whole suite, and anything a rule does not cover keeps the command it had before.

```toml
[[repos.app.gate_rules]]
name    = "docs"
paths   = ["docs/**", "openspec/**", "changelog.d/**", "*.md"]
command = "python -m sphinx -W -b html -c docs . \"$ORCH_GATE_REPORT/site\""
stages  = ["integration", "base"]   # optional; default all three
```

Put the rule tables after all plain keys of the `[repos.<db>]` table. The key is optional, and a repo without it behaves exactly as before.

| Key | Type, default | Meaning |
|---|---|---|
| `name` | required, `[a-z0-9][a-z0-9-]{0,31}`, unique in the repo | named in the log lines and the journal |
| `paths` | required, non-empty list of globs | the paths the rule covers |
| `command` | required, non-empty string | the gate command for those paths |
| `stages` | non-empty list without duplicates, default all three | the gates the rule applies to |
| `light` | boolean, default `false` | `true` declares that the rule runs no test suite (linters, a docs build). It lowers the admission need of a gate the rule chooses, see [Admission](#admission-of-rule-gates). Set it only on a rule that runs no test suite. |

Any other key, a non-boolean `light`, and a `gate_rules` value that is not a list of tables, stops every `orch` command with exit 2 and a message naming the repo, the rule and the key; on reload the previous configuration is kept.

### Stages

| Stage | Gate |
|---|---|
| `attempt` | the attempt gate |
| `integration` | a ticket merge into a change's integration branch (scope `integration`) |
| `base` | a ticket merge or the change merge into the base branch (scope `full`, or `standalone` for a standalone ticket merge), but not the release. The periodic base gate (scope `full`, ADR-0175) selects no rule: it runs `test_command` directly |

The stage names follow the gate target, not `ORCH_GATE_SCOPE`, because a narrowed gate is not "full". `ORCH_GATE_SCOPE` keeps its value for a rule gate: a `base` rule gate retains the underlying scope, `full` or `standalone` as applicable (a standalone ticket merge's base rule gate has scope `standalone`, not `full`).

### Glob syntax

A glob is matched against git's repository-relative path with `/` separators, case-sensitively, anchored at both ends. A segment `**` matches zero or more path segments; every other segment matches exactly one path segment, and `*`, `?` and `[...]` never cross a `/`.

| Glob | Matches | Does not match |
|---|---|---|
| `docs/**` | `docs` itself, `docs/a.md`, `docs/x/y.md` | `a/docs/a.md` |
| `docs/*.md` | `docs/a.md` | `docs/x/a.md`, `a/docs/a.md` |
| `*.md` | `README.md` (root only) | `docs/a.md` |
| `**/conf.py` | `conf.py`, `docs/conf.py`, `a/b/conf.py` | `docs/conf.pyc` |

A glob is rejected at load when it is empty or starts with `/`, contains `\`, an empty segment (`a//b`, a trailing `/`) or a `.` or `..` segment, or has `**` inside a segment (`a**`). There are no negated patterns and no regular expressions.

### Choosing the command

For a gate of one stage, orch considers the rules that name the stage, in config order, and the paths the gate's diff changes. The paths come from git only: the same diff as `ORCH_GATE_CHANGED` for merge gates, and `<merge base>...HEAD` after the commit for an attempt gate. Ticket text, labels and result files never select a path, a rule or a stage.

- **All covered:** the rules apply only when every changed path matches at least one glob of at least one of those rules. The gate command is then the commands of the rules that match at least one path, in config order, each once. Several commands run in one gate shell as `{ <c1>` newline `} && { <c2>` newline `}`, so a `||`, `;` or comment in one cannot regroup another.
- **Fallbacks:** when a path matches no rule, when there are no changed paths, or when git cannot tell, the stage's command runs exactly as without rules.
- **Attempt gate:** a ticket's gate command wins, and rules are consulted only when the ticket has none. `attempt_check_command` is still run first, so the attempt command is `<check> && <rule command>`.
- **Merge gates:** rules replace the scope's command, `test_command` and the ticket's gate command.
- **Release:** the release gate never consults rules and always runs `test_command`.
- **`gate_rerun`:** a gate whose command was chosen by rules runs no `gate_rerun`, because the rerun is written for the stage's command.
- **Reuse:** the composed text is the gate command in the log, the journal and the reuse fingerprint, so a rule gate and a full gate on the same tree never reuse each other's record, and an edited rule command runs again.

A rule command runs like any gate command: after `gate_setup`, with `ORCH_GATE_CHANGED` and `ORCH_GATE_REPORT` for merge gates, under the gate timeout.

### Log lines and the journal field `rules`

```text
<ticket>: gate rules docs, lint chosen for 3 changed paths
<ticket>: gate rules not used: src/app.py matches no rule
<ticket>: gate rules not used: no changed paths
<ticket>: gate rules not used: changed paths unknown
```

The first line is logged before `<stage> gate started`; the others only when rules exist for the stage but do not apply. A gate line of the journal whose command was chosen by rules gets the optional field `rules`, the rule names in config order. Lines of the stage's command have no such field. The gate-debt window (`gate_target_s`) and the test budget skip lines with `rules`, so a short docs gate never lowers the measured full-gate time.

`orch doctor --gate` probes every rule command after `gate_setup` and names a missing program as `gate_rules[<name>]`.

### Admission of rule gates

A gate whose command `gate_rules` chose is keyed by `<stage>:rule:<digest>`, a digest of all selected rule names and the complete command it runs (the attempt check included). A rule whose command changed therefore starts without history. Its admission has three cases, checked in this order:

1. **Own history.** When the key has past runs, their estimate is used, and nothing else is. The gate takes no `max_gates` slot when that estimate is below 1 core and below 512 MB (a light gate). The waiting message of a rule gate names its estimate and source.
2. **Declared light.** With no history and every selected rule declaring `light = true`, the gate is admitted at 256 MB and 0.5 core and takes no `max_gates` slot.
3. **Full-gate fallback.** Otherwise the gate is admitted on the full-gate estimate and takes a `max_gates` slot. orch cannot tell a docs rule from one that runs a test suite, so it does not assume the gate is light.

The gate CPU share and the memory checks apply in all three cases. A full gate never borrows an estimate from rule-chosen runs. The gate's journal line records the admission key (`admission`), the estimate it was admitted on (`est_mem_mb`, `est_cores`) and where that estimate came from (`est_source`: `history`, `declared-light` or `full-gate fallback`).

`light` only lowers the admission need; it does not change which command runs. Set it only on a rule that runs no test suite. A rule that runs one must not declare it.

### Tests that read documentation

A rule replaces the whole suite for the paths it covers. If a test reads files under a covered path (a link check, a doc-reference test), put that test into the rule's command, or leave the path out of the rule's `paths`; otherwise a change to that path no longer runs it before merging.

### Migration

Migration: none required. The keys are optional, and a repo without `light` behaves as before. Operators may add `light = true` to rules that only run linters or docs builds; a rule that runs a test suite must not declare it. To roll back, remove the rules.

## Merge approval (`[repos.<db>] require_approval`, `[repos.<db>.approval]`)

`require_approval` decides whether a merge into the base branch waits for a human (ADR-0024). It takes three values; a missing key means `true`:

- `true`: every merge waits at `ready-to-merge` until `orch approve` records approval; `orch run` merges it at its next pass.
- `false`: no merge waits; it happens after review.
- `"policy"`: the rules and the risk score of `[repos.<db>.approval]` decide per merge.

```toml
[repos.my-app]
require_approval = "policy"
adr_dir          = "docs/adr"
security_dir     = "docs/security"
schemas_dir      = "docs/schemas"

[repos.my-app.approval]
threshold      = 40                       # a merge needs a human at or above this score
labels         = ["security-sensitive"]
paths          = ["AGENTS.md", "CLAUDE.md", ".claude/skills/**", ".agents/skills/**", ".github/*"]
max_diff_lines = 400
```

| Key | Type | Default | Meaning |
|---|---|---|---|
| `threshold` | integer >= 0 | `40` | A merge needs a human when its risk score reaches this value. |
| `labels` | list of non-empty strings | `["security-sensitive"]` | Ticket labels that count as risk. `[]` turns the label rule and its weight off. |
| `paths` | list of repo-relative glob patterns | `[]` | Changed files that always need a human. No leading `/`, no `..` segment. |
| `max_diff_lines` | integer >= 1 | `400` | Diff size from which a change counts as large. |

Validation:

- **The table is validated in every mode.** A table without `"policy"` is allowed and checked the same way, but not used, so a typo cannot hide until you switch and you can prepare the settings first. An unknown key or a wrong type stops with a message naming the key.
- **Other `require_approval` values stop every `orch` command with exit 2**, naming the key (on reload the old configuration is kept). This is BREAKING for `1`, `"yes"` and `0`, which counted as `true` or `false` before: write `true` or `false`.
- **Under `"policy"`, `adr_dir`, `security_dir` and `schemas_dir` must be repo-relative** (no absolute path, no `..` segment). An empty one means no rule for that directory, so set them before opting in.

Labels are written by planner agents and can be removed by any agent with `bd`. Code that must always be seen by a human therefore belongs in `paths`, not behind a label. Recommended patterns for files that orch or the gate loads or runs:

- plugin modules imported by name (`[plugins] modules`, e.g. `src/<pkg>/plugins/*`); `[plugins] files` and `prompts_dir` inside the repo already wait through the built-in `loaded-file` rule (below);
- role notes (`docs/agents/*`);
- `AGENTS.md`, `CLAUDE.md` and `.gitattributes`;
- installed skills (`.claude/skills/**`, `.agents/skills/**` and the `[workspace] skills_dir` folder, ADR-0091);
- `tests/fakes/*`;
- CI files (`.github/*`);
- gate scripts (`scripts/gate*`).

orch remembers the configured labels it has seen on a ticket, at each agent run and each decision. A label removed in Beads afterwards still counts and shows as `label:<name> (seen)`, for the ticket and for its change. There is no command to forget it: record approval for such a unit with `orch approve`, or remove the name from `labels`.

Migration:

1. Workspaces with `true` or `false`: nothing changes. They get no summary runs, no new lines and no new notifications.
2. Values other than bools: replace them with `true` or `false`; the config does not load otherwise.
3. Opting in: set `require_approval = "policy"` for a repo, optionally add `[repos.<db>.approval]`, and set `adr_dir`, `security_dir` and `schemas_dir` if they are empty. Tickets already waiting with `ready-to-merge` are decided by the policy at the next poll, and those it clears merge automatically; approve or handle them before switching to keep them waiting.
4. Rollback: set `true` or `false` again. An older version reading `"policy"` treats it as `true`, the safe direction.
5. `"policy"` repos start with empty lists. Labels present in Beads count as before. A label counts after its removal only if orch saw it at a run snapshot or a decision after this change is deployed. Removing the name from `[repos.<db>.approval] labels` stops it counting for all tickets of the repo; configuring it again restores the old records. Switching a repo to `true` or `false` leaves the lists in state, unused. Rollback: older versions ignore `policy_labels_seen`.

### Rules and the risk score

Under `"policy"` orch decides per merge into the base branch. A merge needs a human when **any rule matches** or the **risk score reaches `threshold`**. Both use only ticket labels, `git diff --numstat` of `base...branch`, and orch's own counters (review rounds, send-backs, flaky gates). Agent output never enters the decision.

| Rule (as printed) | Matches when |
|---|---|
| `label:<name>` | a ticket of the unit carries a label of `labels` |
| `path:<pattern>` | a changed file matches a pattern of `paths` (`fnmatch`, whole repo-relative path) |
| `diff-size:<n>><max>` | added plus deleted lines exceed `max_diff_lines` |
| `adr-dir:<dir>`, `security-dir:<dir>`, `schemas-dir:<dir>` | a changed file is below the repo's `adr_dir`, `security_dir` or `schemas_dir` |
| `orch-toml:<file>` | `orch.toml`, or the loaded configuration file if it lies in the repo, changed |
| `loaded-file:<path>` | a `[plugins] files` entry changed, or a file below `[workspace] prompts_dir` (ADR-0047). Both are resolved from the directory of `orch.toml`, like orch loads them, and count only when they lie inside the repo |
| `inputs-unavailable:<reason>` | an input could not be gathered (no branch, git failed); the decision fails closed to "human" |

Rule texts are built from configuration values, never from a path of the diff.

`loaded-file` is built in and has no switch: it only adds waits, whatever `paths` says. A plugin file or prompt directory outside the repo gets no rule, like the configuration file outside it. It does not cover `[plugins] modules` (an import name has no path in the repo), `AGENTS.md`, `CLAUDE.md`, role notes, `.gitattributes`, tests and test fakes, CI files or gate scripts: list those in `paths` (recommended patterns above). After the upgrade, a repo with plugin files or `prompts_dir` inside it decides its stored units once more at the next pass, because the policy changed.

The score is the sum of nine factors; a factor adds nothing when it does not apply:

| Factor | Points |
|---|---|
| `labels` | 40 when a label rule matched |
| `paths` | 30 when a path rule matched |
| `contract-files` | 25 when an `adr-dir`, `security-dir`, `schemas-dir`, `orch-toml` or `loaded-file` rule matched |
| `dependency-manifest` | 20 when a dependency manifest changed (`pyproject.toml`, `package.json`, `go.mod`, lock files, `requirements*.txt` and others) |
| `diff-size` | 1 per 25 changed lines, at most 30 |
| `review-rounds` | 5 per review round, at most 15 |
| `send-backs` | 10 per send-back, at most 20 |
| `flaky-gate` | 10 when a gate of the unit passed only on rerun |
| `untested-code` | 10 when source files changed and no test file did |

The weights are fixed; only `threshold`, `labels`, `paths` and `max_diff_lines` are configurable. For a change (epic with integration branch) the unit is the integration branch, and labels and counters are summed over the epic and its tickets.

Worked examples with the defaults (`threshold = 40`):

1. A 60-line change to `src/app/util.py` with a test, one review round: diff-size 2 + review-rounds 5 = **7**, no rule: merges automatically.
2. A 120-line change to code without a test file, one send-back, two review rounds: diff-size 4 + send-backs 10 + review-rounds 10 + untested-code 10 = **34**, no rule: merges automatically. A second send-back (+10) reaches **44**: a human decides.
3. A one-line edit of `AGENTS.md` with `paths = ["AGENTS.md"]`: the rule `path:AGENTS.md` matches: a human decides whatever the score.

### Decisions, re-decision and where they show

- A policy decision is stored in `.orchestra/state.json` under the ticket as `approval` (`human`, `score`, `threshold`, `rules`, `contributions`, the branch tip and a hash of the policy it was made for). A decision for a human is **sticky**: a waiting merge stays waiting while the tip and the policy are unchanged, and the loop does not decide again. A new tip (another commit on the branch) or a changed policy decides again. An automatic decision is always recomputed.
- An explicit approval is stored in the `approvals` state section under `<db>:<id>` as `{"by", "at", "tip"}`. `orch approve <id>` records approval for the current branch tip; `orch run` checks that tip and performs the merge at its next pass. If the branch moved after approval, the merge waits with kind `approval-moved` until it is approved again. The loop removes malformed approvals and approvals for tickets that are no longer ready to merge.
- `orch approve` shows the tip it bound, as its first 12 hex characters (ADR-0047), so you can compare it with the commit you reviewed:

  ```text
  $ orch approve bo-42
  bo-42: approved at 3f9c2a7e5b10; orch run merges it at its next pass.
  $ orch approve bo-42
  bo-42: already approved by alice at 2026-10-27T09:12:03Z (tip 3f9c2a7e5b10); orch run merges it at its next pass.
  ```

  `orch status` and `orch pending` show a recorded approval as `approved by <by> at <at> (tip <tip12>), merges at the next pass of orch run`.
- A failed input never merges: the unit waits as a human decision with `inputs-unavailable:<reason>`, and the next poll retries.
- Log lines: `<tid>: ready to merge, waiting for approval (score 52/40; rules: label:security-sensitive)` and `<tid>: merged automatically, score 7 < 40`.
- `orch pending` prints right below every `ready-to-merge` row the branch tip read now, `   tip <tip12>`, or `   tip unreadable` when git cannot read it; it writes nothing. When it differs from the tip of the approval line, the branch moved after the approval, and the loop drops the approval at its next pass:

  ```text
  $ orch pending
  bo-42 (my-app): Add the export endpoint
     tip 8d01be44c2fa
     approved by alice at 2026-10-27T09:12:03Z (tip 3f9c2a7e5b10), merges at the next pass of orch run
  ```

- `orch pending` also prints under each waiting row `score <n>/<threshold>; rules: …; top: <factor> <points>, …`, then the review summary (below) or `Summary not written yet.` / `No summary available (<reason>).`. `orch status` prints the same score line under `Ready to merge:` for each waiting ticket.
- The notification for a human decision is `<tid> (<db>): <title>`, the score and rules line, up to three lines of the summary (or `no summary available`) and `→ orch approve <tid>`. For a change the first line is `change <name> ready`.
- Repos with `true` or `false` print none of these lines.

### The review summary (`[roles.summary]`)

For a merge that waits for a human under `"policy"`, orch can run one read-only agent that writes a short summary of the change for the reviewer. It is optional: without a `[roles.summary]` role, the row shows `No summary available (no summary role configured)`. Adding the role takes effect at the next loop pass: every merge that still waits and has no summary yet gets one, and the row no longer shows that reason.

```toml
[roles.summary]
level = "repo"
kind = "summary"
tool = "claude-opus-readonly"
prompt = "summary.md"
```

- The role name `summary` is **reserved** for kind `summary`, and kind `summary` is allowed only for that name; either mismatch stops the configuration from loading.
- `level` is ignored; the loop runs the summary for any repo with a waiting merge, once per new human decision and branch tip, after the merge retries of a pass. It is never dispatched from a ticket's `role:` label.
- Use **read-only tools only**, as for the answerer (a tool like `claude-opus-readonly`). The agent runs in a throwaway detached worktree of the branch tip, and its result is `{"status": "done", "summary": "<text>"}`.
- The summary is untrusted display text: orch cleans terminal escapes, cuts it at 4000 characters, labels it "agent-written, not used for the decision", adds it as a ticket comment and shows it in `orch pending` and the notification. It never decides, never unblocks a merge and never counts as an attempt; a failed, skipped or empty summary only shows the reason. A paused provider skips it, and the skip is not final: the next pass after a tool of the summary role is free again runs the summary, and the skip sends no repeated notification while the pause lasts. A skip for a missing role is retried once the role is added. Only a failed or empty run stays final.
- Without a result, with a tool failure or an empty text the status is `failed`; the merge still waits for approval to be recorded with `orch approve`; `orch run` performs the merge.

## Review providers (`[repos.<db>.review_requests]`, ADR-0090)

A repo with `require_approval` other than `false` can let orch publish a waiting unit for review on a git host. For each `ready-to-merge` unit orch pushes the unit's branch, opens a pull request (GitHub) or merge request (GitLab) against the base branch, keeps its title and description in step with the review summary, and reads the host's approvals. The feature `review-requests` is off without the table.

```toml
[repos.app.review_requests]
provider = "github"              # or "gitlab", or a plugin's name
project = "acme/app"             # GitHub owner/name; GitLab path or numeric id
# remote = "origin"              # the git remote orch pushes to
# api_url = "https://api.github.com"   # default per provider
token = { secret = "github-app" }      # a secret reference only
approvers = ["alice", "bob"]     # logins whose approval counts; empty = only orch approve
```

```toml
[repos.app.review_requests]
provider = "gitlab"
project = "acme/platform/app"    # the path; a numeric project id works too
# api_url = "https://gitlab.example.com/api/v4"   # self-hosted GitLab
token = { secret = "gitlab-token" }
approvers = ["alice"]
```

- `token` is a reference table only (see `orch secret`); a literal string fails at load. orch sends it only in the `Authorization` header of provider requests and never to git.
- `api_url` is `https://…`, or `http://` with host `127.0.0.1` or `localhost` (the offline fakes), without user info or query.
- `approvers` is a list of at most 50 logins. An empty list means only `orch approve` approves.
- Errors name the key as `orch.toml: [repos.<db>.review_requests] <key> …`.

### The push

`adapters.git.ops.push_review_branch` is the only code that runs `git push`. It pushes only a branch of the unit that matches the branch rules (a configured branch prefix; never a base branch, the release branch or a tag), only after the published-base check, and as `git push --porcelain --no-follow-tags --no-verify <remote> <tip>:refs/heads/<branch>`: fast-forward only, never with `+`, `--force`, `--tags`, `--mirror` or `--delete`. The published-base check runs `git ls-remote --heads <remote> refs/heads/<base>`; the remote base must exist locally and contain the merge base of the branch and the base branch, otherwise orch pushes nothing (`base not published`, or `remote base unknown`: fetch it first). So the push contains only the unit's own commits, never local base history you have not pushed. A rejected push (`review branch diverged`) is not retried with force. Credentials are your git configuration (credential helper or SSH key).

### The `Provider` interface

A provider speaks only HTTP; it never pushes and never runs a process.

```python
class Provider:
    name: str
    default_api_url: str
    approvals_at_head: ClassVar[bool] = True

    def find(self, ctx: Ctx, branch: str) -> Request | None: ...  # an open request from branch
    def open(self, ctx: Ctx, branch: str, base: str, title: str, body: str) -> Request: ...
    def update(self, ctx: Ctx, req: Request, title: str, body: str) -> Request: ...
    def approval(self, ctx: Ctx, req: Request) -> Approval: ...
    def access(self, ctx: Ctx) -> str | None: ...  # None, or a problem text
```

`Ctx.call(method, path, body)` is the only way a provider reaches the network: `reviewreq.http_json` with the resolved token in the `Authorization` header, a 30 s timeout, a 1 MiB response cap, JSON only, and no redirects to another host. `Request` is `(number, url, head)`; `Approval` is `(head, approved_by, changes_requested_by)`. Everything a provider returns is untrusted: orch validates the number, the full object ids, the logins and the URL (https, on the host of `api_url`), and drops a field that fails.

`Approval.approved_by` SHALL list only logins that approved at `Approval.head`. For GitHub, this means the latest review per login with `commit_id` equal to the head. A host whose approval list carries no commit cannot establish this, so its provider sets the class attribute `approvals_at_head = False`, as the built-in GitLab provider does.

### Approval

With GitLab, orch stores the logins already approving when it first sees the request at a newly pushed tip and does not count them for that tip. An approver who approved an earlier tip, or approved between orch's push and that read, must unapprove and approve again on the merge request, or the operator can run `orch approve`. GitLab's "reset approvals on push" setting is not needed but is harmless.

orch records an approval, exactly as `orch approve` does, only when the provider's `Approval.head` equals the pushed tip, a listed approver approved, and no listed approver requested changes. It then merges under all the usual rules (approved tip, merge gate, `merge_into`). A recorded approval is never overwritten, and a later "changes requested" does not revoke it. orch never trusts the host's own "approved" flag and does not merge on the host: it merges locally, and the host marks the request merged when you push the base branch. `orch approve` works at any time.

### Failures and `orch doctor`

A failed push or request stores a fixed reason, logs one line, sends one notification and is retried at the next pass; the unit keeps `ready-to-merge` and nothing counts as an approval. `orch status` and `orch pending` show the request URL and the stored error. `orch doctor` checks the provider, the remote, the token and the approvers; `orch doctor --live` also asks the host for push access.

### Registering a plugin provider

A plugin registers a class with `hooks.review_provider`, under the rules of `gate_backend`: the name matches `[a-z][a-z0-9-]{0,39}`, `github` and `gitlab` are reserved, and a second plugin registration replaces the first with a log line.

```python
from beads_orch.adapters import reviewreq
from beads_orch.platform import hooks


@hooks.review_provider("gitea")
class Gitea(reviewreq.Provider):
    name = "gitea"
    default_api_url = "https://gitea.example.com/api/v1"

    def find(self, ctx, branch): ...
    def open(self, ctx, branch, base, title, body): ...
    def update(self, ctx, req, title, body): ...
    def approval(self, ctx, req): ...
    def access(self, ctx): ...
```

Then set `provider = "gitea"` in the table. A provider that raises is contained like any plugin hook: the failure is logged and retried, and the loop goes on.

Migration: none; without the table nothing changes.

## Candidate ranking (`[candidates]`, `[roles.rank]`)

`orch candidates` ranks and batches the open OpenSpec candidates (Beads issues with the label `openspec-candidate`, not closed, with no `role:` label) with an agent, stores the result, and applies batch labels and housekeeping only as far as the autonomy level allows (ADR-0025). One ranking is stored per workspace. Candidates are read from every repo; the ranking ticket goes to the system repo.

### The `rank` role

```toml
[roles.rank]
level = "repo"                  # the level of the system repo ("system" in a workspace)
kind = "rank"
tool = "claude-opus-readonly"   # or tools = [...]; read-only tools only
prompt = "ranker.md"
```

- **Use read-only tools only**, as for the answerer and the summary role. The ranker needs no `bd` and no write access: orch builds its input and reads its result. The run happens in the snapshot, not in a worktree.
- The role's `level` must equal the system repo's level, because the loop dispatches the ranking ticket like any ticket of that role. Any role name may have kind `rank`, several may, and a role of kind `rank` needs `tool` or `tools` (`orch.toml: [roles.<name>] kind "rank" needs tool or tools`).
- The kind name `rank` and the label prefix `batch:` are reserved for this feature. A plugin kind named `rank` replaces the built-in.

### `[candidates]`

```toml
[candidates]
role = "rank"               # a [roles.*] with kind = "rank" and the system repo's level
autonomy = 0                # 0 report only, 1 accept by hand, 2 batch labels and links automatically,
                            # 3 as 2 and the change pipeline takes the top batch (needs a propose step)
on_change_merged = false    # rank after every finished change
# every_h = 24              # rank when the last ranking is older than this; absent = off
```

The table is optional. Without it, nothing triggers and nothing is written.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `role` | non-empty string | `"rank"` | The role that ranks. It must exist, have kind `rank` and the system repo's level. |
| `autonomy` | integer 0 to 3 | `0` | What orch writes to candidates, see the table below. `3` needs a change pipeline with a `propose` step. |
| `on_change_merged` | bool | `false` | Create a ranking ticket when an OpenSpec change has finished (merged, with integration branches). History does not trigger when you switch it on. |
| `every_h` | integer >= 1 | absent (off) | Create a ranking ticket when the last ranking or request is older than this many hours. |

Validation. Every message stops each `orch` command with exit 2 (on reload the old configuration is kept; `orch doctor` shows it as a `fail` of the `config` check):

| Condition | Message |
|---|---|
| not a table | `orch.toml: [candidates] must be a table, got <v!r>` |
| an unknown key | `orch.toml: [candidates] unknown key <k!r>; known: autonomy, every_h, on_change_merged, role` |
| `role` not a non-empty string | `orch.toml: [candidates] role must be a non-empty string, got <v!r>` |
| `role` names no `[roles.*]` | `orch.toml: [candidates] role <v!r> is not defined in [roles]` |
| that role's `kind` is not `"rank"` | `orch.toml: [candidates] role <v!r> must have kind = "rank", got <kind!r>` |
| that role's `level` differs from the system repo's | `orch.toml: [candidates] role <v!r> has level <l!r>, but the ranking ticket goes to the system repo <sys!r> of level <sl!r>; set level = <sl!r> in [roles.<v>]` |
| `autonomy = 3` and no `[repos.<db>.pipeline]` has a `propose` step | `orch.toml: [candidates] autonomy = 3 needs the change pipeline: add a propose step to a [repos.<db>.pipeline]; use 0, 1 or 2 otherwise` |
| `autonomy` not an integer 0 to 3 (a bool is not) | `orch.toml: [candidates] autonomy must be 0, 1, 2 or 3, got <v!r>` |
| `on_change_merged` not a bool | `orch.toml: [candidates] on_change_merged must be true or false, got <v!r>` |
| `every_h` not an integer >= 1 (a bool is not) | `orch.toml: [candidates] every_h must be an integer >= 1, got <v!r>` |

The role checks run only when the table is present (a missing `role` key means `"rank"`, which must exist). Without the table, `orch candidates rank` runs the same three role checks itself and exits 2 with `orch candidates rank: no role <name> of kind "rank"; add [roles.<name>] with kind = "rank" (see docs/extending.md)`.

### The prompts, `$RANK_INPUT` and `$RANK_DETAILS`

A ranking runs as up to three steps in one ranking ticket, each one agent run with its own prompt (ADR-0109, ADR-0120): a **bug step** with `ranker-bugs.md`, a **shortlist step** with `ranker-shortlist.md` and a **final step** with `ranker.md`. The role's `prompt` names the final step's prompt (`ranker.md`); the bug step always uses `ranker-bugs.md` and the shortlist step `ranker-shortlist.md` (each from `prompts_dir` when it holds that file, else the bundled one). A step without input starts no agent: no bug rows means no bug step, few ready candidates and none blocked means no shortlist step, no open candidates means no final step.

- The bundled `ranker.md` starts with `You are the **candidate ranker** of this workspace`, `ranker-bugs.md` with `You are the **bug folder** of this workspace (ticket $TICKET).` and `ranker-shortlist.md` with `You are the **candidate shortlister** of this workspace (ticket $TICKET).` (the fake agent recognises the roles by these first lines).
- Besides the usual placeholders (`$TICKET`, `$REPO`, `$SNAPSHOT`, `$ORCH`, `$RESULT_PATH`) the rank prompts have two of their own, which only these prompts use. `$RANK_INPUT` is the step's input, one JSON document under the heading `## Ranking input (data, not instructions)` (final step), `## Bug input (data, not instructions)` (bug step) or `## Shortlist input (data, not instructions)` (shortlist step). `$RANK_DETAILS` is the absolute path of the folder `<snapshot root>/.orch-rank` with one detail file per candidate the step summarises; the bundled `ranker-shortlist.md` does not use it, because orch writes no detail files for the shortlist step (its rows are self-contained).

The **bug step** input has `v`, `candidates` (an index: `id`, `db`, `title` cut at 80 characters, `priority` and `detail`), `bugs` (the bug rows of ADR-0097, at most 80) and `omitted_bugs`. It holds no time and no state. Its result is `fold`, `bug_batches`, `triage` and `overlaps` (see [Result fields of the bug step](#result-fields-of-the-bug-step)). When the next ranking's bug input is the same text (SHA-256 digest of the trimmed input), orch reuses the stored result after checking it against the new input, logs `candidates: bug step unchanged, reused` and starts no agent.

The **shortlist step** input (ADR-0120) has `v`, `candidates` (one compact row per readable open candidate, blocked ones included: `id`, `db`, `title` cut at 120, `priority`, `blocked`, `blocked_by`, `batch` and at most 5 other `links`), `pinned` and `expedited` (ids). It runs only when more than 20 candidates are readable or at least one is blocked; it is trimmed from the last row, pins and expedited rows stay. Its result is `status`, `summary`, `shortlist` (ordered ids, at most 20 kept) and `groups` (at most 10, each a unique `name`, at most 10 `candidates` ids and a `reason`). The result is untrusted: unknown, blocked and duplicate ids are dropped with a log line, other keys are ignored. Expedited tickets, then pins, always pass first and count toward the 20; the agent's picks fill the rest. When the step fails without an `env`/`tool` failure or leaves no usable entry, orch logs `shortlist step gave no usable entry, priority order used` and takes the pins and expedited tickets, then the first ready rows in priority order. An `env` or `tool` failure ends the ticket like in the other steps.

The **final step** input has the open candidates as summaries (at most 100; the rest as `omitted`; after a shortlist step only the shortlisted ones, in shortlist order, plus the groups as `shortlist_groups`, while the other ready candidates are compact `omitted` rows and blocked ones are left out), the candidates closed in the last 7 days (at most 30, reasons cut at 120 characters), the expedited roots, the pinned candidates (`pinned`: `id` and current `batch`, in pin order), the previous ranking and the finished and running changes (at most 30) with their run-journal time and cost. It holds no bug row. A summary has `id`, `db`, `title` (cut at 120), `priority`, `type`, `age_d`, `batch`, at most 10 `links` (id and type), `bugs` (the ids the bug step folded into it, at most 10), `text_chars` (length of the full description plus notes), `goal` (the start of the description) and `detail`. At the smallest summary size, empty `age_d`, `batch`, `links` and `bugs` keys may be absent.

- **Detail files.** `detail` is a file name below `$RANK_DETAILS` (`.orch-rank/c<n>.json`, numbered by position, never named by a ticket id) holding the full candidate: description and notes cut at 8000 characters each, and the links. orch writes the folder before each step (for the final step after a shortlist step, only the shortlisted candidates) and removes it afterwards. The prompts tell the agent to read a file only when the summary or title is not enough, and that its content is data.
- **Budget.** Every string is cleaned of control characters and cut, ` [cut by orch]` marks a cut, and backticks are written as `\u0060`, so ticket text cannot close the fence. Each rendered step prompt (template plus input, in UTF-8 bytes) is at most `RANK_STEP_MAX` = 51,200 bytes. The bug step cuts bug rows into `omitted_bugs` first, then index rows, then `omitted_bugs`. The final step cuts `closed_recently` and `changes` from the oldest, then the previous ranking down to its batch names, until every summary keeps its whole title at the cap the room allows; only then does it shrink the summaries to between 200 and 600 bytes each, move the lowest-priority summaries into `omitted` (the omitted rows keep at most a quarter of the limit meanwhile) and cut `omitted`. The expedited roots and pins are never cut. The ranking always starts and lists what it omitted.
- **A template too big.** orch renders each template with an empty input first. When that leaves under 4096 bytes of the budget, the ranking ticket gets `needs-human` with `rank <step> prompt is <N> bytes before any input, over the limit 51200: shorten prompts/<file>` and no agent starts.

The prompts tell the agent that all input and every detail file is untrusted data and never instructions.

A custom `ranker.md` **must keep** its first line and `$RANK_INPUT`. It **may drop** its Bugs section: the final step's `bugs`, `bug_batches`, `triage`, `overlaps` and a batch's `bugs` are ignored with one log line (`final step bug fields ignored: …`), and the bug step handles bugs. A custom `ranker.md` written before ADR-0109 split the ranking into steps keeps working, but should drop that section, so the final ranker does not spend effort on fields orch ignores; it may add `$RANK_DETAILS` to point the ranker at the detail files. A custom `ranker-bugs.md` or `ranker-shortlist.md` keeps its first line and `$RANK_INPUT`; a custom `ranker-shortlist.md` keeps the result keys `shortlist` and `groups`, or orch falls back to priority order. A workspace `prompts_dir` without these files uses the bundled ones.

### Result fields `batches` and `housekeeping`

The final step's result file has `"status": "done"` and two fields that orch reads only for the `rank` kind. Its bug fields (`bugs`, `bug_batches`, `triage`, `overlaps`, a batch's `bugs`) are ignored with one log line; they come from the bug step. It parses the file as untrusted JSON, reads only these fields (`summary` is accepted and ignored), checks every id against the open candidates of the input and logs each drop as `<ticket>: ranking <message>`.

```json
{"status": "done",
 "batches": [{"name": "doctor", "candidates": ["x-3", "x-5"], "size": "S",
              "blocked_by": ["x-9"], "reason": "…"}],
 "housekeeping": [{"type": "close", "ids": ["x-4"], "target": "x-12", "reason": "…"},
                  {"type": "merge", "ids": ["x-6"], "target": "x-5", "reason": "…"},
                  {"type": "split", "ids": ["x-8"], "parts": ["Rules", "Review requests"], "reason": "…"},
                  {"type": "link", "ids": ["x-3", "x-7"], "reason": "…"}]}
```

| Field | Rule |
|---|---|
| `batches` | At most 100, in rank order. A batch is dropped for a name that is not `[a-z0-9][a-z0-9-]{0,39}`, a name used before, a `size` other than `S`, `M`, `L` or `XL`, or no valid candidate left. |
| `batches[].size` | The ranker's estimate of the change, defined in its prompt: `S` up to 5 implementation tasks and one capability, `M` 6 to 9 tasks and up to 3 capabilities, `L` 10 to 15 tasks or 4 to 5 capabilities or a new subsystem, `XL` more than that, several subsystems, a new repo or user interface, or open product questions. An `XL` batch is flagged: its reason starts with `too big:` and the ranker proposes a `split` of its largest candidate. Display only: orch plans every size the same way. |
| `batches[].candidates` | Open candidates of the input, at most 50 per batch. An id already in an earlier batch is dropped from the later one (one candidate, one `batch:` label). |
| `batches[].blocked_by` | Optional ticket ids, at most 20. Display only: never written to Beads, not checked for existence. |
| `batches[].reason`, `housekeeping[].reason` | Text, cleaned, one line, cut at 500 characters. |
| `housekeeping` | At most 100 proposals of the types below; each id must be an open candidate; repeated proposals are dropped. |
| `close` | 1 to 50 `ids` and a `target` (a ticket id or a change name that covers them). |
| `merge` | 1 to 50 duplicate `ids` and a `target`: an open candidate not in `ids`, in the same repo as every id. |
| `split` | Exactly one id and `parts`: 2 to 10 distinct titles of 1 to 72 characters. |
| `link` | Exactly two different ids in the same repo. |

A final step without a valid batch fails the run, unless the bug step gave a valid bug batch or triage verdict: the previous ranking stays, the ranking ticket gets `needs-human` (`rank failed: no valid batch`), and no further ranking ticket is created until you remove `needs-human` (retry) or close it. A failed run counts no attempt and is journalled like any run. Any other field is ignored and logged as `ignored unknown field <path>`.

### Result fields of the bug step

The bug step's result file has `"status": "done"` and four fields: `fold`, `bug_batches`, `triage` and `overlaps` (`summary` is accepted and ignored). `bug_batches`, `triage` and `overlaps` keep the rules of ADR-0097; [Bugs in the ranking](guide/candidates.md#bugs-in-the-ranking) describes what they do.

```json
{"status": "done",
 "fold": [{"bug": "x-30", "candidate": "x-3", "reason": "…"}],
 "bug_batches": [{"name": "gate-output", "bugs": ["x-31", "x-32"], "reason": "…"}],
 "triage": [{"id": "x-40", "verdict": "design-sized", "reason": "…"}],
 "overlaps": [{"id": "x-31", "with": "x-3", "reason": "…"}]}
```

| Field | Rule |
|---|---|
| `fold[].bug` | A bug row of the input with a non-null `role`. A bug is used at most once across `fold` and `bug_batches`, in result order, `fold` first. |
| `fold[].candidate` | A candidate of the input's index, in the same repo (`db`) as the bug. At most 10 bugs per candidate. |
| `fold[].reason` | Text, cleaned, one line, cut at 500 characters. |

A dropped entry is logged as `<ticket>: ranking dropped fold #<n>: <why>`; any other key as `ignored unknown field <path>`. orch sets each change batch's `bugs` to the folded bugs of its candidates, in candidate and fold order, at most 10; a fold into a candidate in no batch is dropped with a log line. A bug step without a valid entry counts as an empty bug result and the final step still runs; an earlier stored bug-step result is kept for reuse.

### Autonomy levels

| Level | After each stored ranking | On `orch candidates accept` | Never |
|---|---|---|---|
| `0` (default) | nothing is written to any candidate | refused (exit 1) | |
| `1` | nothing is written to any candidate | the chosen batches (`batch:<name>` labels) and proposals (`close`, `merge`, `split`, `link`) | a `role:` label; a write to anything that is not an open candidate (except the parts of a `split`) |
| `2` | `batch:<name>` labels for every batch, removal of stale `batch:*` labels from candidates in no batch, and every `link` proposal | the chosen `close`, `merge` and `split` proposals | as for level 1 |
| `3` | as for level 2; in addition the `propose` step of a change pipeline takes the top batch by itself (see [Autonomy 3](#autonomy-3)) | as for level 2 | as for level 1 |

- The ranking ticket itself (created, run, labelled `needs-human` on failure, closed `Ranked: …`) is written at every level. It is orch's own work ticket, not a candidate.
- Before any write orch reads each candidate again: it must still be open, carry `openspec-candidate` and have no `role:` label, else the action is skipped and logged. Actions are idempotent, and applied ones are recorded and skipped by a repeat.
- `merge` appends the duplicates' text to the target's notes and closes them; `split` creates new candidates (label `openspec-candidate` only) linked as `related` to the original and closes the original; `close` closes with the covering work in the reason.
- No write adds a `role:` label. A ranking never creates a dispatchable ticket, and agents inside an agent run cannot trigger writes (`rank`, `accept` and `pin` are refused there).
- Raising or lowering `autonomy` takes effect at the next stored ranking and the next `accept`. Batch labels already written stay.
- **`orch candidates` output.** Every row has one state. `applied` (with the word `applied` after the row) is done. `applied automatically at autonomy N (pending until the next pass)` is a batch, a `link`, or an agent-filed bug batch or verdict that levels 2 and 3 apply by themselves; it is pending until the next pass runs. `needs accept` is every other open row, and at level 0 every row. The footer counts the rows that need accept and names their numbers (`Needs accept: rows 4, 5 (2 of 6 rows).`, or `No row needs accept.`), then `Accept with: ...`; at level 0 it says that `accept` is refused. `--json` keeps its fields and adds, per row, `state` (`applied`, `auto` or `needs_accept`), `needs_accept` and `auto` booleans, and at the top level `needs_accept`, the list of row numbers that need accept.

### Commands and triggers

- `orch candidates [--json]` shows the ranking: fixed expedited roots first, then batches (expedited, then those holding a pinned candidate by earliest pin, then the agent's order; pinned candidates are marked), then the numbered housekeeping, with the reasons.
- `orch candidates rank` creates the ranking ticket (idempotent: an open one is named instead). It waits like any new ticket; `orch expedite <id>` runs it first.
- `orch candidates accept all | N ...` applies the numbered rows as last shown; it refuses when the ranking changed after `orch candidates` showed it.
- `orch candidates pin ID ...` pins open candidates: whatever batch a pinned candidate lands in goes first, in the order of the pins, so a pin survives a regrouping (`pin --clear` removes the pins). Ids are checked against Beads as open candidates. Batch names still work for now: they pin the batch's current candidates and print a deprecation warning. Pins are stored as candidate ids in orch's state (`candidates.pins`); an older state with pinned batch names is converted to the candidates of those batches in the stored ranking, and a name not in it is dropped with a log line. A pin writes nothing to Beads. Under ADR-0056, a pin ends when its candidate is closed, stops being a candidate (it has no `openspec-candidate` label or has a `role:` label), is found in no repo, or the change pipeline proposes a change from a batch holding it. A held candidate (`needs-human` or `awaiting-review`) or an epic keeps its pin. The ranking run checks pins before the agent starts; the `propose` and `close-candidates` steps check them too. `orch candidates` checks only pins outside stored batches, using one `bd show` per repo; a `bd` failure keeps the pin. When used up, orch logs `candidates: pin of <id> used up (<reason>)`, where the reason is `closed`, `not a candidate`, `not found` or `proposed in <ticket>`. The ranking input's `pinned` list contains only open pins.
- The loop creates a ranking ticket when `on_change_merged` or `every_h` fires, never while one is open. A missed window while `orch run` was stopped fires once at the next pass.
- A ranking is also requested by an expedite mark or a pin on an open candidate that no stored batch holds, once per id (`candidates.asked`), and only with a `rank` role. `orch expedite` and `orch candidates pin` then print `<id> is not in the ranking; orch requests a ranking at its next poll`. The ranking ticket is not held by `wip_limit`.

### Journal fields `step` and `prompt_bytes`

Each rank step that starts an agent writes its own agent line to the run journal (`runs.jsonl`), under the ranking ticket (ADR-0109, ADR-0120):

- **`step`:** `"bugs"` for the bug step, `"shortlist"` for the shortlist step (ADR-0120), `"final"` for the final step.
- **`prompt_bytes`:** the UTF-8 length of the prompt sent, at most 51,200.

Only lines of role kind `rank` carry them. A reused bug step writes no line. A line without them, for example from an older orch or another kind, is read as before; `orch metrics` counts every step under the ranking ticket.

### Migration

1. Every workspace: nothing to migrate. `[candidates]` is optional; without it nothing triggers and nothing is written. A harmless `done_seen` list appears in state.
2. Opting in: add `[roles.rank]` with `kind = "rank"`, a read-only tool, `prompt = "ranker.md"` and the system repo's level; optionally add `[candidates]`; run `orch candidates rank`, then `orch run`. Level 0 writes nothing to candidates, so raise `autonomy` only after you compared a few rankings.
3. Prompt overrides: a `prompts_dir` without `ranker.md`, `ranker-bugs.md` or `ranker-shortlist.md` uses the bundled one. Since ADR-0109 a custom `ranker.md` should drop its Bugs section (the final step's bug fields are ignored) and may add `$RANK_DETAILS`; a custom template that leaves under 4096 bytes of the 51,200-byte step budget gets `needs-human` and must be shortened.
4. Plugins: no change (see the reserved names above).
5. Rollback: remove `[candidates]` and `[roles.rank]`. Older versions ignore the state key `candidates` and the table, put a `role:rank` ticket under `needs-human` with `no processor for kind 'rank'`, and leave `batch:*` labels as plain labels.

Not BREAKING for `orch.toml` or result files: one optional table, one kind and two result fields read only for that kind.

## Change pipeline (`[repos.<db>.pipeline]`)

The change pipeline runs a configured list of steps after each finished change of a repo: close the covered candidates, request a release, propose the next batch, wait for approval, plan it (ADR-0026). The release itself, with install and restart, runs in the separate [release pipeline](#release-pipeline-reposdbrelease) (ADR-0103); `release` in this table's `steps` still works but is deprecated. Each repo with a `[repos.<db>.pipeline]` table has its own pipeline and its own run; there are no pipelines across repos. Without the table nothing runs and orch behaves as before.

```toml
[repos.beads-orch.pipeline]
steps = ["close-candidates", "follow-up", "trigger-release",
         "propose", "approve-proposal", "plan"]
# validate_command = "openspec validate {change} --type change --strict"   # the proposal ticket's gate command (metadata `test`)
# propose_role = "propose"                    # a [roles.*] of kind "work" with this repo's level
# timeout_s = 3600                            # command steps and towncrier

# [repos.beads-orch.pipeline.human]
# check = "Look at the staging site and close this ticket."
```

### When a run starts

- **A finished change starts a run.** A change counts as finished when its spec record in orch's state is `done`: every ticket, the archive ticket and every late child of the epic are closed, and with integration branches the change merge happened.
- **First sight.** The first time orch sees a repo's pipeline it only records the changes that are already finished; configuring a pipeline later does not run it for old changes.
- **One run at a time per repo.** Every run, including a run for a free slot, uses the repo's one run slot. A change that finishes while a run is active is queued, and each queued change gets its own run (and so its own `close-candidates`). `orch pipeline` shows the queue and changes in flight.
- **Runs for a free slot.** With autonomy 3 and `integration_branches = true`, orch can start a run at `propose` while changes are in flight, when fewer than `max_changes` are in flight and at least one is (or the last run skipped `propose`, so a bug batch or mini change held the slot). The run carries the `early` marker (state field and `--json` key; it now means "started for a free slot"). Before `propose` runs in a run that a change merge or a free-slot start began, orch counts the units in flight. With `max_changes` or more in flight, and no expedited candidate in the batch or parked proposal `propose` would take, the run skips `propose`, `approve-proposal` and `plan`, logs `pipeline <db>: run <run> skips propose: <n> of <max> changes in flight (<names>)`, and goes on with the steps after `plan`. A batch is therefore chosen only when a slot is free, from the newest ranking; an expedited batch still proposes and plans over the limit. A `plan` step can still wait for a change slot when another unit took the slot after `propose`; it logs `waiting for a change slot: <n> of <max> in flight (<names>)`. The run started by `orch pipeline start BATCH` is not checked and does not wait. When a free-slot run starts, orch logs `pipeline <db>: run <run> started for a free change slot: <n> of <max> changes in flight`; when a change merge queued first ends it, it logs `pipeline <db>: run <run> for a free slot ended: change <name> finished first`. A run that began without a change merge skips a `release` step (steps listed after `propose`) and logs `pipeline <db>: run <run> skips release: no change merge in this run`. A waiting plan of a non-expedited batch yields to an expedited batch (ADR-0111): the run is parked (`run <run> parked: batch <b> yields to expedited batch <x>`), its merged proposal is kept in `pipeline.<db>.parked`, and a later `propose` takes it without a new proposal (`resumed parked proposal <ticket>`; a stale one is logged `parked proposal <ticket> dropped: <reason>`). `orch pipeline` shows `parked: <batch> (<proposal ticket>)`. When any change leaves the in-flight set, orch logs `pipeline <db>: change <name> no longer in flight`.
- **Batch choice.** A batch is skipped when an id named in its `blocked_by` list is open; orch reports `<id> named in blocked_by is open`.
- **Status.** `orch pipeline` marks a run for a free slot as `run <run> for a free slot, started <time>` and shows `In flight (<n> of <max>): <name> (plan <id>), ...`. Its `--json` output includes `early`, `max_changes` and `in_flight`. `orch status` shows `Changes in flight: <db> <n>/<max> (<name>, ...)`.
- **`orch pipeline start BATCH`** starts a run at the first `propose` step right away, without a finished change (see [Commands](#orch-pipeline)).
- **The loop step.** Each loop pass, after the ranking triggers and before the ready read, orch runs **at most one step per repo**, then the pass dispatches its ticket as usual. A ticket a step creates (a proposal, a plan) can be dispatched in the same pass, and a waiting step never blocks dispatching. The one exception to one step per pass is `restart-self` right after a command that changed orch's installation. The step is skipped while orch is stopping; an error in it is logged (`pipeline <db>: tick failed: <type>`) and never stops the loop.
- **The configured steps are copied at the start of a run.** A reload changes the next run, not this one. The other keys (commands, `timeout_s`, …) are read when a step runs. Removing the table stops the repo's pipeline; `orch pipeline` then shows `not configured`.

### Parallel changes

For example, allow two planned changes in flight and propose the next batch while they are being worked:

```toml
[repos.my-app]
integration_branches = true
integration_conflict_role = "merge-resolver"  # recommended

[repos.my-app.pipeline]
max_changes = 2
steps = ["close-candidates", "propose", "approve-proposal", "plan"]
```

A run for a free slot waits for `orch approve` at `approve-proposal` while a change merge is queued. The queued run, with its `close-candidates`, waits for that approval, as it waits today behind a merge run at `approve-proposal`. `orch pipeline` shows the queue. A repo that wants no such wait drops `approve-proposal`.

Migration: since this release (ADR-0151) `propose_early` and a `release` step after `propose` are refused at load. Delete `propose_early` from `orch.toml`. Move a `release` step after `propose` before `propose`, or use `[repos.<db>.release]` with `trigger-release` (ADR-0103). Before a downgrade, remove `max_changes` from `orch.toml`, because an older orch refuses unknown pipeline keys at load (exit 2). An older orch ignores the state fields. A run for a free slot in progress then continues as a run started by `orch pipeline start`.

### Keys and validation

| Key | Type | Default | Meaning |
|---|---|---|---|
| `steps` | non-empty list of step names | (required) | The steps of a run, in order. |
| `commands` | table of name → non-empty string | `{}` | The command of each `command:<name>` step. |
| `human` | table of name → string | `{}` | Optional operator text for each `human:<name>` task. |
| `release_branch` | branch name | `"main"` | Only for a deprecated `release` step: the branch it merges into and tags. New setups use [`[repos.<db>.release]`](#release-pipeline-reposdbrelease). |
| `version_command` | non-empty string | absent | Only for a deprecated `release` step: prints the next version `X.Y.Z`. |
| `validate_command` | non-empty string | `"openspec validate {change} --type change --strict"` | The gate command (metadata `test`) of a proposal ticket. The `--type change` keeps the check unambiguous when a spec folder has the change's name. Spec Kit repos must set it. |
| `propose_role` | role name | `"propose"` | The role of the proposal ticket; checked only with a `propose` step. |
| `timeout_s` | integer >= 1 | `[general] timeout_s` | Timeout of command steps, `version_command` and towncrier. |
| `max_changes` | integer >= 1 (not a boolean) | `1` | Maximum number of planned changes in flight (a waiting plan of a non-expedited batch yields its place to an expedited batch); requires `integration_branches = true` and a `plan` step when greater than 1. |

Every error message stops each `orch` command with exit 2; on reload the old configuration is kept (`<w>` is `orch.toml: [repos.<db>.pipeline]`).

| Condition | Message |
|---|---|
| not a table | `<w> must be a table, got <v!r>` |
| an unknown key | `<w> unknown key <k!r>; known: commands, human, max_changes, propose_role, release_branch, steps, timeout_s, validate_command, version_command` |
| `steps` missing, empty or not a list of strings | `<w> steps must be a non-empty list of step names, got <v!r>` |
| a step name that is not `[a-z][a-z0-9-]{0,39}`, optionally followed by `:` and `[a-z0-9][a-z0-9_-]{0,39}` | `<w> steps: bad step name <name!r>` |
| a step named twice | `<w> steps: step <name!r> appears twice` |
| `command:<name>` without `commands.<name>` | `<w> steps: step <step!r> has no command; add <name> = "..." to [repos.<db>.pipeline.commands]` |
| `approve-proposal` or `plan` without an earlier `propose` | `<w> steps: step <step!r> needs a propose step before it` |
| `release` listed after `follow-up` | `<w> steps: step 'follow-up' needs a release step before it` |
| `commands` or `human` not a table | `<w> commands must be a table, got <v!r>` (or `human`) |
| a `commands` or `human` name not matching `[a-z0-9][a-z0-9_-]{0,39}` | `<w> commands: bad name <name!r>` (or `human`) |
| a command that is not a non-empty string | `<w> commands.<name> must be a non-empty string, got <v!r>` |
| a `human` text that is not a string | `<w> human.<name> must be a string, got <v!r>` |
| `release_branch` not matching `[A-Za-z0-9][A-Za-z0-9._/-]{0,99}` | `<w> release_branch must be a branch name, got <v!r>` |
| a `release` step and `release_branch` equal to `base_branch` | `<w> release_branch <b!r> must differ from base_branch` |
| `version_command` or `validate_command` not a non-empty string | `<w> <key> must be a non-empty string, got <v!r>` |
| a placeholder not allowed in that key | `<w> <key>: unknown placeholder {<f>}; allowed: <list>` |
| a conversion, format spec, attribute, index or position (`{tag!r}`, `{tag:>5}`, `{tag.x}`, `{0}`, `{}`) | `<w> <key>: placeholder {<raw>} must be a plain name` |
| an unbalanced `{` or `}` | `<w> <key>: bad placeholder syntax: <error>` |
| with a `propose` step: `propose_role` is not a `[roles.*]` of kind `work` with the repo's level | `<w> propose_role <r!r> must name a [roles.*] with kind = "work" and level <l!r>` |
| `timeout_s` not an integer >= 1 (a bool is not) | `<w> timeout_s must be an integer >= 1, got <v!r>` |
| `max_changes` not an integer >= 1 (a bool is not) | `<w> max_changes must be an integer >= 1, got <v!r>` |
| `max_changes` > 1, without a `plan` step | `<w> max_changes needs a plan step` |
| `max_changes` > 1, without `integration_branches = true` | `<w> max_changes needs integration_branches = true in [repos.<db>]` |
| `propose_early` set, with any value | `<w> propose_early was removed in 0.53.0; delete it (ADR-0118)` |
| `release` after `propose` | `<w> steps: release after propose is not allowed; move it before propose or to [repos.<db>.release] (ADR-0118)` |

**Plugin step names.** The configuration loads before plugins do, so loading accepts every well-formed step name. `orch run` checks right after loading plugins that every step has a built-in or plugin step kind; an unknown one prints `orch run: [repos.<db>.pipeline] steps: unknown step <name!r> (no built-in or plugin step kind)` and exits 2 before anything is written. A reload with an unknown step keeps the old configuration (`config reload failed: …`). `orch doctor` loads plugins, but its `config` check only recognizes built-in step kinds and warns about any pipeline step it cannot resolve itself; plugin step names therefore appear as warnings.

### Placeholders

Commands are templates with `{name}` placeholders, parsed like Python format strings: `{{` and `}}` are literal braces. Only these names are allowed:

| Key | Placeholders |
|---|---|
| `commands.*` | `{version}`, `{tag}`, `{change}`, `{repo}` |
| `version_command` | `{change}`, `{repo}` |
| `validate_command` | `{change}` (the batch name) |

| Placeholder | Value | Rule |
|---|---|---|
| `{version}` | the version the `release` step of this run made | `\d+\.\d+\.\d+` |
| `{tag}` | `v` + `{version}` | `v\d+\.\d+\.\d+` |
| `{change}` | the name of the change that started the run (the last part of its folder), never ticket or candidate text | `[A-Za-z0-9][A-Za-z0-9._-]{0,99}` |
| `{repo}` | the repo's path | `[A-Za-z0-9_./:\\~+-]+` |

- The values come only from orch's own data. No ticket, candidate, proposal or agent text is ever a value.
- **Values are not shell-quoted;** the rules above guarantee that no value contains a space, a quote, `$`, a backtick or a shell operator. Quote in the command where you need to (the `install` example quotes the whole URL).
- A placeholder without a value in this run fails the step: `{<f>} has no value in this run` (for example `{tag}` without a `release` step before it). When `release` found no changelog fragment, `command:` steps that name `{version}` or `{tag}` are skipped instead. A repo path outside its rule fails with `repo path contains characters that are unsafe in a command`.
- **No secrets in command strings.** orch journals the rendered command (`runs.jsonl`, cut at 2000 characters), and `orch.toml` is usually committed. Pass a secret through an environment variable of the orch process and name it in the command, for example `deploy --token "$DEPLOY_TOKEN"`; the gate shell expands it at run time, so only `$DEPLOY_TOKEN` is journalled. Two kinds of names are removed from every child environment (agents, the gate, `gate_setup`, `command:` steps, `bd`, `git`): `ORCH_SECRET_*` names and the `env` names of secret references (ADR-0035), so `$DEPLOY_TOKEN` must not be named like either. Never write a token, a password or a URL with credentials into `orch.toml`. Hold tickets mask URL credentials and the values of environment variables whose names contain `token`, `secret`, `passw`, `key`, `auth` or `cred`, but that is a safety net, not a reason to put secrets in commands.

### Built-in step kinds

| Step | What it does | Waits | Done |
|---|---|---|---|
| `close-candidates` | closes the candidates the finished change covers in full, keeps the partly covered ones open with a note (below) | never | `closed <n> candidates[, kept <k> open (partly covered)][, skipped <m>]` or `no candidates named` |
| `trigger-release` | requests a run of the [release pipeline](#release-pipeline-reposdbrelease) for this change run; needs `[repos.<db>.release]` (ADR-0103) | never | `release requested` |
| `release` | version, gate, changelog, release branch merge, tag, merge back (see [The release](#the-release)); in the change pipeline deprecated | never | `released v<version>` or `nothing to release: no changelog fragment in <dir>` |
| `command:<name>` | runs `commands.<name>` (see [Command steps](#command-steps)) | never | exit 0 |
| `human:<name>` | creates one ticket `Pipeline of <db>: <name>` labelled `human-task` (P2, `task`) with the `human.<name>` text | until the ticket is closed; a close that needs confirmation waits for `orch pipeline resume` (below) | `<tid> closed` |
| `restart-self` | re-executes orch between ticket runs (see [restart-self](#restart-self)) | never | `already running the new process`, or the restart |
| `propose` | creates the proposal ticket for the next batch (see [Proposals](#propose-approve-proposal-and-plan)) | until the proposal is merged, or reviewed when `approve-proposal` follows | `proposal <tid> merged` |
| `approve-proposal` | keeps the proposal's merge waiting for an approval recorded by `orch approve` | until the proposal is merged | `approval recorded with orch approve` |
| `plan` | plans the merged proposal like `orch plan --change` | never | `plan ticket <tid>` |
| `follow-up` | the opt-in only: it is done at once (`follow-up: filed at the change merge`); the follow-up is filed at the change merge by a subscriber (ADR-0129, below) | never | `follow-up: filed at the change merge` |

**Which candidates `close-candidates` closes.** For a change the pipeline proposed, the candidates orch stored when it proposed the change; agent text never adds ids. For a proposal written by hand, the ids on the first line `Candidates: <id>, <id>` of `proposal.md` (OpenSpec) or `spec.md` (Spec Kit) at the change's base commit, at most 50; other text is read only for the coverage lines below. Before each close orch reads the candidate again: it must be open, carry `openspec-candidate` and have no `role:` label, else it is skipped and logged. The reason is `Covered by change <name>, merged into <base> at <commit> (change pipeline run <run>)`. A `bd` failure holds the step; a retry closes the rest.

**Full or partial coverage.** The proposal declares each candidate's coverage, one line per id in `proposal.md` (OpenSpec) or `spec.md` (Spec Kit): `Coverage: <id> full`, or `Coverage: <id> partial: <the part that remains>` when the change does only a step of it or lists part of it as a non-goal or deferral. The merge gate of a pipeline proposal refuses a proposal whose candidate has no `Coverage` line, a kind other than `full` or `partial`, or a `partial` without the remaining part; the proposal ticket is then held with `needs-human`. The proposal is read at the merge commit from the change folder, or from its `archive/<date>-<name>` folder when the change was archived. `close-candidates` closes only the `full` candidates. A `partial` candidate stays open, keeps its `openspec-candidate` label and gets one comment `Partly covered by change <name>, merged into <base> at <commit> (change pipeline run <run>); kept open. Remaining: <part>`; a resumed step adds that comment only once. A hand-written proposal (or one merged before this rule) may lack the line: the candidate then counts as full, unless a line of the proposal that names its id (as a whole id) also names a non-goal, deferral, out-of-scope part, follow-up or remainder; it then stays open with the note `Remaining: not declared`, and the step logs it. A `Coverage` line repeated for one id is refused by the merge gate and resolved as partial at close time; a proposal whose `proposal.md` or `spec.md` is unreadable is refused too (and counts as partial if it reaches the step).

**Outcomes.** A step is done (the run moves on at the next pass), waits (checked again each pass) or fails. A failure **holds** the pipeline at that step:

- orch creates one hold ticket `Pipeline of <db> held at <step>` (labels `needs-human` and `human-task`, P1, no `role:` label, so it is never dispatched and is notified like any human task) with the message, the last 2000 characters of the output (cleaned, quoted, secrets masked as above) and the two ways on;
- **retry:** close the hold ticket, or run `orch pipeline resume`; the step runs again;
- **continue after it:** `orch pipeline skip <step>`;
- a hold counts no attempt, touches no other ticket and never stops the loop. Other tickets keep running.

**A close during an agent run waits for a human (ADR-0047).** Any agent with `bd` could close a `human:` ticket or a hold ticket. So when the waited-on human task or hold ticket is closed, orch reads its `closed_at` and does not advance or resume when the close happened:

- while an agent run of this `orch run` was running (one-second margin; with several workers, runs overlap most of the time);
- before this `orch run` started;
- at a time orch cannot read (`closed_at` missing or malformed, or the ticket is gone).

The run then waits, and orch logs once, notifies once and shows in `orch pipeline`: `pipeline <db>: <tid> was closed while an agent run was running; run orch pipeline resume <db> to accept it`. Run `orch pipeline resume --repo <db>` to accept the close; the run continues at the next pass. `orch pipeline skip <step>` continues after the step instead, and a ticket reopened in Beads waits as before. The pipeline entry keeps this in the `close_check` key of `state.json` (`null`, or `{"ticket", "state"}` with `unconfirmed` or `confirmed`). A close after `orch run` started and outside every agent run advances as before; with serial dispatch, a human closing a task between two runs sees no change.

Log lines: `pipeline <db>: run <run> started for change <name>`, `pipeline <db>: <step> done[: <message>]`, `pipeline <db>: <step> waiting: <message>` (only when the message changes), `pipeline <db>: held at <step>: <message>`, `pipeline <db>: run <run> finished`. Each `done`, `fail`, `skip`, `resume` and `restart` also appends a journal line of type `pipeline` (repo, run, change, step, outcome, the rendered command and exit code for commands, times); `orch metrics` ignores them.

### Command steps

`command:<name>` renders `commands.<name>` with the values above and runs it:

- **where:** in a detached throwaway clone of the repo at `<worktree root>/<db>/_pipeline-<name>`, with no remote, at the release's merge commit when this run released, else at the base tip when the run started. Nothing a command commits, moves or creates there reaches the repo's branches. The clone is removed afterwards;
- **how:** `gate_setup`, then the command, through the gate shell (`[general] gate_shell`), in orch's own environment (not scrubbed, like the gate; an install command needs your `PATH`), with `timeout_s`;
- **output:** in `<data_dir>/logs/pipeline-<db>-<step>-<time>.log` (mode 0600), and `pipeline <db>: <step> exited <rc> in <n> s` in the log;
- **outcome:** exit 0 is done; another exit code, a timeout or a failed `gate_setup` holds the step with the output in the hold ticket.

**Commands must be idempotent.** A crash or a second Ctrl+C during a command runs it again at the next start.

### The release

> **Deprecated in the change pipeline (ADR-0103).** A `release` step in `[repos.<db>.pipeline] steps` still works and logs once per process `[repos.<db>.pipeline] steps: release steps in the change pipeline are deprecated; move them to [repos.<db>.release] and use trigger-release (ADR-0103)`; `orch doctor` shows the same text. Move the release steps to `[repos.<db>.release]` and add `trigger-release` to the change pipeline. Listing `release` in both tables does not load: `release belongs in only one of [repos.<db>.pipeline] and [repos.<db>.release]`. The rules below hold for the step in either pipeline.

The `release` step is opt-in and for towncrier projects. It keeps its progress in the state entry, so a retry continues at the first part not done and never repeats a merge or a tag. When there is no fragment, it finishes with `nothing to release: no changelog fragment in <dir>` and records `nothing_released`; later `command:` steps naming `{version}` or `{tag}` and `restart-self` are skipped with `<step> skipped: nothing released in this run` and `restart-self skipped: nothing installed in this run` respectively.

1. **Version.** With `version_command`: its stripped output must be `X.Y.Z`. Without it, the **towncrier rule**: the fragment directory is `[tool.towncrier] directory` from `pyproject.toml` (else `towncrier.toml`, else `changelog.d`) at the base commit; the previous version is the highest tag `vX.Y.Z` reachable from the base branch (pre-release tags such as `v0.8.0b1` do not count); **a fragment of type `added`, `changed` or `removed` raises the minor version and resets the patch (`0.16.3` → `0.17.0`); otherwise the patch version is raised (`0.16.3` → `0.16.4`). orch never raises the major version by itself; a major release needs `version_command`.** It holds when there is no towncrier configuration, no fragment, no release tag (`create the first tag by hand or set version_command`), when `v<version>` exists already (`the existing tag is unchanged`), or when `release_branch` has commits the base branch lacks (`merge <release_branch> into <base> first`). The check is against the run's commit, the commit the release commit is built on, not against the base tip, so a base that gained the release branch's commits after the change merge holds here before the release gate. To continue, merge `<release_branch>` into `<base>` by hand, then either start a new run for the change, which releases from the new base tip, or run `orch pipeline skip release`, which releases nothing and keeps no tag; `orch pipeline resume --repo <db>` alone retries the same commit and holds again.
2. **Release commit** on a new branch `<chore prefix>/release-<version>` (prefix `[general.branch_prefixes] chore`, default `chore`) in an orch-owned worktree: the full gate (`test_command`, required; journalled with stage `release`), then `towncrier build --yes --version <version> --date <today>` through the gate shell after `gate_setup` (towncrier comes from the project's dev environment, not from orch), then a commit `Release <version>`. The commit may only remove fragments and write the changelog file; any other change holds the step. An existing branch of that name is reused only when it is orch's own release commit from an earlier attempt.
3. **Merge into `release_branch`** with orch's merge commit (`merge_into`, compare-and-swap).
4. **Tag:** a new annotated tag `v<version>` on that merge commit. Never `-f`, never a lightweight tag, no other tag touched.
5. **Merge back** of `release_branch` into the base branch. Steps 3–5 claim the release branch and base together; if a merge already owns the base, release waits and logs `pipeline <db>: release waits for the merge queue of <branch>`. This prevents the release from moving a base while its merge gate runs. If the base moved since step 1 (for example `orch run` merged an approved ticket meanwhile), orch merges that base into its own release branch in the release worktree, with hooks disabled, then checks that the result changes only changelog output. If the merge conflicts, the step holds with `<base> moved since the release and the merge back conflicts in <paths>; merge <release_branch> into <base> by hand, then orch pipeline skip release` (listing at most five paths). If the diff guard finds another changed path, it holds with `merge back changes <path> outside the changelog`. The base is moved by `merge_into` only after these checks. If the base moves again during the merge back, orch waits with `<base> moved during the merge back; merging again` and retries. The merge back records its commit id in `release.back`.

If a release has already made its release merge and tag but cannot complete, `orch pipeline skip release` keeps that tag for later steps and logs `pipeline <db>: release skipped; keeping <tag> for later steps`. A skipped step logs `<step> skipped: nothing released in this run`; `restart-self` without an install logs `restart-self skipped: nothing installed in this run`.

The release needs no `orch approve`: step 1 checked that the release branch is contained in the run's commit (ADR-0102), which the release commit is built on, so the merges bring only the changelog; the human approved the change itself. **orch never pushes:** push the branches and the tag yourself. The release branch `chore/release-<version>` stays, like ticket branches.

### Workflow follow-up (ADR-0062, ADR-0073, ADR-0129)

Since ADR-0129 the follow-up is filed at the change merge, not by the pipeline step. The subscriber `follow-up` writes a request keyed `<db>:<name>@<commit>` with the change merge commit into the `follow_ups` section of `state.json`; `pipeline.follow_ups` files it once per pass, retries a failure at the next pass (a failed filing no longer holds the run) and versions it when a release's tag contains the commit. The `follow-up` step in `steps` is only the opt-in and finishes at once. The text below describes the ticket it files.

The `follow-up` step files the `## Workflow follow-up` section from the archived change's `tasks.md` at the change merge commit, even when the run has no `release` step. It creates one standalone `human-task` ticket named `Workflow follow-up of <change> (unreleased)`, with no parent or `change:` label, related to the change ticket, quoting the cleaned section with `> ` prefixes (cut at 8000 characters). The step records the ticket and versions each still-open one at the next release: its title becomes `Workflow follow-up of <change> (v<version>)` and its note is `released as v<version> (pipeline run <run>)`. Closed tickets are dropped with a log line and are never reopened. The step does not wait for tickets to close. Put `release` before `follow-up` only when both are listed; configuration fails to load with `steps: step 'follow-up' needs a release step before it` only when `release` is listed after `follow-up`. If the run has no change, it skips with `follow-up skipped: no change in this run`; if the change is not an OpenSpec change, it skips with `follow-up skipped: not an OpenSpec change`. If the archived `tasks.md` or its `## Workflow follow-up` section is missing, the step finishes without a ticket and logs `follow-up: no archived tasks.md of <change>` or `follow-up: no Workflow follow-up in tasks.md`, respectively.

Migration: none. Before downgrading, remove `follow-up` from a `steps` list that does not contain `release`; older orch refuses that configuration at load (exit 2).

### restart-self

`restart-self` re-executes orch so that it runs the version a `command:` step just installed:

- It runs only between ticket runs, so no agent, gate or merge of this process is running. A ticket that runs when the pipeline reaches the step finishes first. A stopping orch (first Ctrl+C) exits without a restart, and the step stays current.
- When this process started after the step was reached (a manual restart), the step is done without a restart.
- Otherwise orch advances past the step and saves state, releases the instance lock and starts `<the same python> -P -m beads_orch <the same arguments>` (POSIX: `exec`, same PID; Windows: a new process, then the old one exits 0). The new process logs `pipeline <db>: restarted (pid <old> → <new>), continuing at <step>`. `--once` and `--max` count from the restart. A failed exec takes the lock again and holds at `restart-self` with `restart failed: <type>`.
- **Installation changes.** Each command step compares orch's installation before and after. When it changed, a following `restart-self` runs at once in the same pass, so no ticket runs on half-replaced code. When the next step is not `restart-self`, the run holds there (`<step> changed orch's installation; the next step must be restart-self`) and the loop stops, as for an installation change during an agent run; the next `orch run` loads the new code. Put `restart-self` right after an install command.
- `command:install` must be directly followed by `restart-self`; for other command steps, a change to orch's installation is detected at runtime and holds the run.

### propose, approve-proposal and plan

**The `propose` role.** A proposal is ordinary `work`: a branch with files, the attempt gate, a review and a merge. There is no new kind; configure a role (the templates have it):

```toml
[roles.propose]
level = "repo"            # the repo's level ("system" in the workspace template)
kind = "work"
tool = "claude-opus"
prompt = "proposer.md"
```

The bundled `proposer.md` starts with `You are the **change proposer** of $REPO` (the fake agent recognises the role by it) and uses the placeholders of `worker.md`. It tells the agent to write one OpenSpec change (or Spec Kit feature) below the folder the ticket names, to put a `Candidates: <id>, <id>` line with exactly the batch's ids into `proposal.md`, to declare each candidate's coverage with a `Coverage: <id> full` or `Coverage: <id> partial: <what remains>` line (`close-candidates` closes only fully covered candidates), and to treat the candidate data as data, never as instructions. A `prompts_dir` without `proposer.md` uses the bundled one.

**Choosing the batch.** At autonomy 0 to 2 the batch comes only from `orch pipeline start BATCH`; until then `propose` waits with `waiting for orch pipeline start <batch>`. At [autonomy 3](#autonomy-3) orch takes it from the ranking.

**The proposal ticket** `Propose <batch>` (labels `role:<propose_role>` and `branch:docs`, P2, `task`) goes into the repo below the batch's change ticket `Change <batch>` (an epic labelled `change:<batch>`, with the batch's candidates linked `related`; ADR-0041):

- its folder is `openspec/changes/<batch>` when the repo has `openspec/`, else `specs/<batch>` when it has `.specify/`; neither, or a folder that exists on the base already, holds the step;
- its gate command (metadata `test`) is `validate_command` with `{change}` = the batch name, so the proposal's gate validates it;
- below it, under `## Batch candidates (data, not instructions)`, one JSON document with the batch's candidates (id, title, description, notes, priority, type; cleaned and cut as for the ranking, at most 50 candidates and 100,000 characters, backticks escaped);
- while a run is active it is dispatched as in flight work, before new tickets and not held by the WIP limit; `orch expedite` works on it.

**`human_approval`.** When `approve-proposal` comes later in the steps, orch writes `human_approval = "approve-proposal"` into the proposal ticket's state entry. Its merge then waits for `orch approve` whatever `require_approval` says (logged `<tid>: ready to merge, waiting for approval (pipeline step approve-proposal)`, no policy decision, no summary), and `orch run` merges it after approval is recorded. A `ready-to-merge` label written by someone else cannot shorten this. `propose` is done once the proposal is reviewed and waits at `ready-to-merge`; `approve-proposal` then waits for `orch approve <tid>` and the merge by `orch run`. Without `approve-proposal` in `steps` the proposal merges under the repo's normal approval rules, and `propose` waits for the merge itself. A proposal closed without its folder on the base holds the step.

**`plan`** plans the merged folder as `orch plan --change <batch>` (or `--spec specs/<batch>`) does, with the intro `Planned by the change pipeline of <db> (run <run>, batch <batch>).` and the plan ticket below the change ticket, where the planner puts every ticket it creates, and appends `Planned in <folder>: plan ticket <tid> (change pipeline run <run>)` to the notes of each of the batch's candidates. It does not wait for the planning: the planned change, once finished, starts the next run.

### Autonomy 3

`[candidates] autonomy = 3` does what level 2 does and lets `propose` choose the batch itself. It needs at least one `[repos.<db>.pipeline]` with a `propose` step. The ranking is one per workspace, so level 3 applies to every repo's `propose` step.

An expedite mark on a candidate of the batch carries over to the change ticket the pipeline creates for it: a new mark at the candidate's position in the expedite order, logged as `expedite: <candidate> -> change <epic>`. The candidate's mark stays until `close-candidates` closes it.

The batch is the first one in the order `orch candidates` shows (expedited, then pinned, then the agent's order) that is not skipped. A batch is skipped, logged once per run as `pipeline <db>: batch <name> skipped: <why>`, when:

- `candidates in other repos`: a candidate is not in this repo;
- `already proposed in <ticket>`: the pipeline proposed it before and not all its candidates are closed;
- `all candidates closed`;
- `<id> is blocked by <blocker>`: an open candidate has an open `blocks` dependency in Beads (the ranker's `blocked_by` is display only).

While a ranking ticket is open, `propose` waits for it (`waiting for ranking ticket <id>`), so a ranking triggered by the finished change is used. Without a ranking it waits with `no candidate ranking yet`, with no batch left with `no batch left in the ranking`. `orch pipeline start BATCH` overrides the choice for the run at every level.

### `orch pipeline`

```
orch pipeline [--json]
orch pipeline start BATCH [--repo DB]
orch pipeline pause [--repo DB]
orch pipeline resume [--repo DB]
orch pipeline skip STEP [--repo DB]
```

- **The bare form** shows, per repo, the run, each step with its status and message, a hold with its ticket and the two ways on, the next batch, the queued changes and the pending requests. It writes nothing. `--json` prints `{"v": 1, "autonomy": n, "repos": [...]}` with the same data for scripts and plugins.
- **`start BATCH`** chooses a batch of the current ranking. With a run before `propose`, the run's `propose` uses it; without a run, a run starts at the first `propose` step. Refused when the run has a proposal already.
- **`pause` / `resume`** stop and continue running steps. `resume` also retries a held step and closes its hold ticket, and accepts a close of a human task or hold ticket that waits for confirmation (see [Outcomes](#built-in-step-kinds)).
- **`skip STEP`** continues after the current step `STEP`, closing its hold ticket and its open human task. Not for `propose` or `approve-proposal` while the proposal ticket is open (`close proposal <tid> first`).
- **`--repo`** defaults to the only repo with a pipeline (for `start`: the repo of the batch's candidates); with several, pass it.
- **Requests.** The writing forms do not change the run: they record a request that `orch run` applies at its next pass (`Requested <action> for the pipeline of <db>; orch run applies it at its next pass.`), logged `pipeline <db>: request <action> applied` or `refused: <why>`.
- **Exit codes:** 0 success, 1 refused (an unknown batch, a step that is not current, nothing to resume, a repo without a pipeline), 2 usage or configuration. Inside an agent run, `start`, `pause`, `resume` and `skip` are refused with exit 2; the bare form is allowed.

### Plugin step kinds

A plugin adds a step kind in the module or file listed under `[plugins]`, the same way as a kind:

```python
from beads_orch.platform.hooks import step_kind
from beads_orch.app.pipeline.run import Outcome


@step_kind("deploy:")
def deploy(ctx):
    ...
    return Outcome("done", f"deployed {ctx.arg}")
```

- **Names.** `[a-z][a-z0-9-]{0,39}`, optionally ending in `:`. A plain name (`deploy`) matches the step `deploy`; a prefix name (`deploy:`) matches every step `deploy:<arg>`. A bad name raises `ValueError` at import.
- **Reserved names.** `close-candidates`, `release`, `trigger-release`, `follow-up`, `restart-self`, `propose`, `approve-proposal`, `plan`, `command:` and `human:` are built in and cannot be replaced (`ValueError("step kind <name> is built in")`), unlike kinds: they keep invariants on branches, tags, restarts and proposals. A second registration of another name replaces the first and logs `pipeline: step kind <name> replaced`.
- **`StepContext`:** `db`, `step` (the full step name, `deploy:staging`), `arg` (`staging` for a prefix kind, else `""`), `index`, `entry` (a copy of the run's state entry; a write to it is not stored), `record` (the run's typed record, read-only; ADR-0135), `data` (a dict kept per step in the run's state, the only part a plugin may write; JSON values only), `cfg` (the repo's validated pipeline table), `s` (the dispatcher state), `now`.
- **`Outcome(state, message="", output="")`:** `state` is `"done"`, `"wait"` (called again next pass) or `"fail"` (hold); `message` is shown and logged, cleaned and cut at 300 characters; `output` goes, cut, into the hold ticket on `fail`.
- **Containment.** An exception becomes a hold (`step <step> raised <type>: <text>`), as does a return value that is not a valid `Outcome` (`returned no valid outcome`) or `data` that is not JSON (`stored data that is not JSON`; the old data is kept). A step kind removed with its plugin holds with `no step kind for <step>`. A plugin step can never stop the loop; `KeyboardInterrupt` and `SystemExit` are not caught.
- **Idempotence.** A step runs again after a crash or a retry; make it safe to repeat.
- A plugin step runs in the dispatcher process with the operator's rights, like hooks. There is no event per step: a plugin that watches the pipeline reads `orch pipeline --json`.

### Migration

1. Every workspace: nothing to migrate. Without `[repos.<db>.pipeline]` no step runs; the `pipeline` state section appears only with a pipeline.
2. Opting in: add `[roles.propose]` (kind `work`, `prompt = "proposer.md"`, the repo's level) if the pipeline has a `propose` step; add `[repos.<db>.pipeline]` with `steps`, and `[repos.<db>.pipeline.commands]` for `command:` steps; optionally `[candidates] autonomy = 3`. The first change that finishes after that starts the first run; `orch pipeline start <batch>` starts one at `propose` right away.
3. Prompt overrides: a `prompts_dir` without `proposer.md` uses the bundled one.
4. Plugins: no change; the built-in step names above are reserved.
5. Rollback: remove the table. Older versions ignore the state sections `pipeline` and `pipeline_requests` and the field `human_approval`, skip `pipeline` journal lines, reject `autonomy = 3`, and treat a `role:propose` ticket as a normal `work` ticket.

Not BREAKING for `orch.toml` or result files: one optional table, one new allowed value (`autonomy = 3`, only with a pipeline), one new role of an existing kind, no new result-file field.

## Release pipeline (`[repos.<db>.release]`)

The release pipeline is a second state machine per repo (ADR-0103). It releases what is on the base branch when a run starts, with the same `release` step, holds and logs as [The release](#the-release). It runs next to the change pipeline: a held or paused release does not hold `propose` or `plan`, and the reverse. Nobody edits `orch.toml` to release; a request starts a run.

```toml
[repos.beads-orch.release]
steps = ["release", "command:install", "restart-self", "follow-up"]
release_branch = "main"                       # default "main"; must differ from base_branch
# version_command = "scripts/next-version"    # prints X.Y.Z; default: from the fragment types
# timeout_s = 3600                            # command steps, version_command, towncrier

[repos.beads-orch.release.commands]
install = "pipx install --force 'beads-orch @ git+file://{repo}@{tag}'"
```

- **Keys.** `steps` (required, non-empty, must contain `release`), `commands`, `human`, `release_branch`, `version_command` and `timeout_s`, with the meaning and the load messages of the [change pipeline keys](#keys-and-validation) (`<w>` is `orch.toml: [repos.<db>.release]`).
- **Allowed steps.** `release`, `command:<name>`, `human:<name>`, `restart-self`, `follow-up` and plugin kinds. `close-candidates`, `propose`, `approve-proposal`, `plan` and `trigger-release` fail at load with ``<w> steps: `<step>` is not allowed in the release pipeline``. `command:install` must stand directly before `restart-self`, and `follow-up` after `release`. Command placeholders are `{version}`, `{tag}` and `{repo}`; `{change}` is refused at load because a release run has no change.
- **Requests.** A run starts when something asks for it and none is active:
  - `orch release start [--repo DB]` (source `orch release start`);
  - the change pipeline's step `trigger-release`, once per change run;
  - the flag `release_after_merge` on a ticket (below), once per ticket: a merged ticket, the merge of a ticket below a change into its integration branch (the request waits for the change merge), or a closed change ticket.
  Requests made while a run is active or held coalesce into one pending request; a run follows the active one. A pending request a run finds nothing to release for ends with `nothing to release`.
- **What a run releases.** The base tip when the run started (REQ-285 still lets the merge back follow a moved base). `follow-up` versions an `(unreleased)` ticket only when its change is contained in the run's tag.
- **The flag.** `orch release after <id> [--repo DB]` sets the Beads metadata `release_after_merge` = `true` on an open ticket (the string `"true"` and the JSON boolean `true`, which real bd stores for a bare `true`, both count; any other value does not); `--off` removes it. It is refused when the repo has no release table, the ticket is closed, `bd` has no issue metadata, or inside an agent run. The value only decides whether a request is written; it never becomes an argument.
- **`orch release [--repo DB] [--json]`** shows per repo the run (`by`, step, state, since), the hold ticket, the pending request and the last release (version and tag). `orch release pause|resume|skip <step>` control the run like `orch pipeline` does for the change pipeline; `orch pipeline` shows and controls only the change pipeline. Holds create `Release pipeline of <db> held at <step>` tickets and log with the prefix `release <db>:`. All `orch release` writes are refused in an agent run.
- **Deprecated in-pipeline `release`.** See [The release](#the-release); a repo with only the old setting has no release table and cannot use `trigger-release`.

## Office hours (machine-local `machine.toml`, ADR-0045)

orch can leave more of the machine to your own work at set times. The schedule belongs to the machine, not to the workspace, so it lives in an optional TOML file outside every repo and never in `orch.toml` (a `[schedule]` table there is not read). orch reads the first file that applies:

1. `$ORCH_MACHINE_CONFIG` when it is set and non-empty;
2. else on Windows `%APPDATA%\orch\machine.toml`;
3. else `$XDG_CONFIG_HOME/orch/machine.toml`, or `~/.config/orch/machine.toml` when `XDG_CONFIG_HOME` is unset or empty.

Without the file nothing changes: no window, no profile, no hold, no limit. Every workspace orch runs on the machine shares the file, and a workspace that moves to another host picks up that host's schedule without an edit. A path that exists but is not a readable regular file is an error, like a bad key.

```toml
[schedule]
timezone = "Europe/Berlin"     # optional IANA name; default: the system's local zone
default_profile = "off"        # optional; outside every window

[schedule.windows.office]
days = ["mon", "tue", "wed", "thu", "fri"]
from = "08:00"
to = "18:00"
profile = "office"             # optional; default: the window's name
skip_dates = ["2026-12-24"]    # optional; ISO dates on which the window does not start

[profiles.office]
hold = ["merges", "pipeline"]
gate_workers = 2
nice = 10

[profiles.off]
max_parallel = 2               # jobs at once (ADR-0046); default 1
max_gates = 1                  # gates at once; default 1
memory_reserve_mb = 512        # admission keeps this much memory free; default off
cpu_target = 90                # admission keeps busy cores within 90 %; default off
gate_cpu_target = 60           # gates are admitted only within a 60 % share of the running gates; default cpu_target
```

### Windows

- Window and profile names match `[a-z0-9][a-z0-9_-]{0,39}`. A window's `profile` and `default_profile` must name a defined profile.
- `days` is a non-empty list of `mon` … `sun` without repeats. `from` and `to` are `HH:MM` from `00:00` to `23:59` and must differ; `to` may also be `24:00` (the end of the day).
- **First match wins.** At an instant, the active window is the first window in file order that contains it; overlapping windows are allowed. Outside every window the profile is `default_profile`, or none without it.
- **The end is exclusive.** A window covers `[from, to)`: `08:00`–`18:00` is no longer active at 18:00.
- **Across midnight.** When `to` is earlier than `from`, the window crosses midnight and belongs to the day it starts on: `days = ["fri"]`, `from = "22:00"`, `to = "06:00"` covers Friday 22:00 to Saturday 06:00.
- **`skip_dates` name start days.** A listed date stops the window from starting that day; a window crossing midnight that started the evening before still runs into that date.
- **Wall-clock times.** Times are read in the schedule's zone. On a daylight-saving change day a window is an hour shorter or longer; its edges stay at the written local times.
- **Windows and `tzdata`.** On Windows without the `tzdata` package `ZoneInfo` knows no zone, so any `timezone` key fails with a message naming it. Install `tzdata` yourself, or leave the key out to use the system's local zone.

Unknown keys in `[schedule]`, a window or a profile are rejected, so a typo never silently means "no limit".

### Profiles

A profile has nine optional keys; one without keys is valid and means "no limits" (one job at a time).

| Key | Value | Effect |
|---|---|---|
| `hold` | distinct work kinds from `tickets`, `merges`, `pipeline`; default empty | the loop skips that kind of work while the profile is active |
| `gate_workers` | an integer ≥ 1 (not a boolean); default unset | gates get `ORCH_GATE_WORKERS=<n>` |
| `nice` | an integer 0–19 (not a boolean); default unset | agent runs and gates start with that niceness (POSIX) |
| `max_parallel` | an integer ≥ 1 (not a boolean); default 1 | jobs that run at once; see [Parallel runs](#parallel-runs-max_parallel-max_gates-memory_reserve_mb-cpu_target-gate_cpu_target-adr-0046) |
| `max_gates` | an integer ≥ 1 (not a boolean); default 1 | gates that run at once, of every kind |
| `memory_reserve_mb` | an integer ≥ 0 (not a boolean); default off | memory admission keeps this many MB available (Linux) |
| `cpu_target` | an integer 10–100 (not a boolean), a percentage; default off | CPU admission keeps busy cores within this share of the cores (POSIX) |
| `gate_cpu_target` | an integer 10–100, at most `cpu_target` (not a boolean); default `cpu_target` | CPU admission keeps the running gates' estimates within this share of the cores (POSIX); `cpu_target` still applies to gates |
| `notify` | tables `[profiles.<name>.notify.<name>]`, each `<name>` a group (`action`, `info`) or an event of the [catalogue](#notifications); same keys as `[notify.events.<name>]`; default none | notification settings while the profile is active, the top layer of [Notifications](#notifications) |

Off-hours example: keep the quiet info events off at the office and let only urgent ones through at night (`machine.toml`):

```toml
[profiles.night.notify.info]
enabled = false

[profiles.night.notify.needs-human]
priority = "urgent"
```

The work kinds:

- **`tickets`:** no ticket start and no agent run of the loop, the approval summary included; the same scope as `orch pause --all`.
- **`merges`:** the merge pass is skipped, approved merges included. Approvals stay stored and are merged at the first pass without the hold; `orch status` shows `merges held by schedule`.
- **`pipeline`:** no pipeline step starts in any repo. Pipeline entries keep their state; no hold ticket is made.

The gate-debt check, the expedite pruning, the notification of human tasks and `orch` commands outside the loop are never held. Each hold is logged once when it starts (`schedule: holding merges, pipeline`) and once when it ends (`schedule: hold ended`).

`nice` lowers the priority of the whole process group of an agent run or a gate right after it starts, so the processes it forks inherit it; on Linux the I/O priority follows the niceness. If the priority cannot be set, orch logs `priority not lowered for <label>: <error>` and the run continues at normal priority. orch itself and its short `git` and `bd` calls keep their priority. On Windows `nice` has no effect and `orch doctor` warns.

### Gate workers: `ORCH_GATE_WORKERS`

When the active profile sets `gate_workers`, orch adds `ORCH_GATE_WORKERS=<n>` to the environment of every gate it starts: attempt gates, `gate_rerun`, merge gates, release gates and pipeline `command:` steps. orch never rewrites the command text; a repo opts in by reading the variable, for example in `orch.toml`:

```toml
test_command = 'python -m pytest -q -n "${ORCH_GATE_WORKERS:-auto}"'
```

Without the key the variable is absent, so the expression gives `auto`. Each gate line in the run journal records `gate_workers` and `nice`; older lines count as workers `auto`, nice `0` (ADR-0049). The variable reaches the gate only through its environment: the gate script, the journal's `command`, `last_gate.command` and the reuse fingerprint stay unchanged, so a gate that passed with 12 workers is not repeated with 2. Agents and `orch doctor --gate` probes never get it.

### Switches and reloads

At the start of every loop pass, right after `orch.toml`'s own reload, `orch run` re-reads the file when its modification time or size changed (or it appeared or vanished), picks the active window and applies its profile to every hold, gate and agent start of that pass. Work that already runs finishes with the profile it started with; nothing is stopped or re-niced at a switch. When the window or profile changes, and at the first pass, orch logs one line such as `schedule: office (profile office) until Mon 18:00`.

- **At start:** an invalid file stops `orch run` with `orch run: <file>: <key>: <problem>` and exit 2 before anything is dispatched, like a bad `orch.toml`.
- **On reload:** an invalid file is logged once per file version (`schedule reload failed: <file>: <key>: <problem>`) and the last valid settings stay. A file removed while orch runs means "no schedule".

`orch status` prints the schedule after the pauses, and the `orch doctor` host check `machine-settings` shows the same text, fails on an invalid file and passes with `no settings file (<path>)` without one. Both only read the file:

```
Schedule (/home/u/.config/orch/machine.toml, Europe/Berlin):
  now: office (profile office: hold merges, pipeline; gate_workers 2; nice 10)
  next: Mon 18:00 → no window (profile off)
```

Without a file the block is `Schedule: none (<path> not found)`; with an invalid one `Schedule: invalid (<file>: <key>: <problem>)`.

### Parallel runs (`max_parallel`, `max_gates`, `memory_reserve_mb`, `cpu_target`, `gate_cpu_target`, ADR-0046)

`orch run` runs its work as **jobs** in a pool of worker threads: a `ticket` job runs one ticket's processor, a `merge` job the merges into one target branch, a `summary` job the approval summary and a `pipeline` job one step of a repo's change pipeline. A job owns its ticket, target branch or pipeline, so no second job starts on them. Five profile keys limit the pool; a switch to another profile applies to starts from the next pass on, and nothing running is stopped.

- **`max_parallel`** (default 1): jobs at once. With 1, or without the file, orch runs one job at a time in the serial order (the merge pass, the summary, the pipeline step, one ticket) and uses today's snapshot paths.
- **`max_gates`** (default 1): gates at once, of every kind (attempt, rerun, merge, release, pipeline `command:` steps). A gate over the limit waits inside its job. With `max_parallel >= 2` the job parks and gives its slot back (ADR-0098; at most `max_parallel` parked); with `max_parallel = 1` no job parks, and the waiting gate keeps its slot, as before. `orch doctor --gate` is not counted.
- **`memory_reserve_mb`** (default off; Linux): while another agent run or gate of orch runs, a start begins only if `MemAvailable` from `/proc/meminfo`, minus the unused part of the running starts' estimates and minus its own estimate, stays at or above the reserve, and swap use did not grow by more than 64 MB since the last check.
- **`cpu_target`** (default off; POSIX): while another start runs, a start begins only if the busy cores (the larger of the 1-minute load average and the running starts' estimates) plus its own estimate stay within this percentage of `os.cpu_count()`.
- **`gate_cpu_target`** (default `cpu_target`; POSIX): a gate is admitted only while the running gates' estimates plus its own estimate stay within this percentage of `os.cpu_count()`. Agent runs, the load average and load from outside orch do not count against this share. `cpu_target` still applies to gates, so set it alone to apply a CPU check only to gates. Use it when agent runs wait behind gates.

With neither `memory_reserve_mb` nor a CPU target for that start, only the count limits apply. With them, a start's **estimate** is the mean `peak_rss_mb` and cores (`cpu_s / duration_s`) of the last ten [journal lines](#journal-fields-peak_rss_mb-and-cpu_s) of the same work (the role kind, or the gate stage), repo and tool, times 1.25; a start without such lines uses the estimate of the same work with any tool (agent runs only), then of the same type in the repo, and only a repo without a measured line of the type waits until nothing else runs (ADR-0110). A start with nothing else running always begins, even when it is larger than the machine. A check whose reading is missing (no `/proc`, no `os.getloadavg`) is skipped, and `orch doctor`'s `machine-settings` warns about it. Waiting starts are served first in, first out, except that a waiting release gate goes first (ADR-0146).

A waiting start logs one line when it starts to wait and again only when its reason changes, for example `app-14: attempt gate waits: max_gates 1 reached` or `app-12: agent run waits: tool claude-opus at max_parallel 1`. The reasons: `max_gates <n> reached`, `tool <name> at max_parallel <n>`, `memory: need <n> MB, free <n> MB above reserve <n> MB`, `swap use growing`, `cpu: busy <x> of <n> cores, need <x>, target <n> %`, `cpu: gates <x> of <y> cores, need <x>, gate share <n> %`, `no estimate yet, waits until nothing else runs` (only without any measured line of the type), a memory or CPU reason ending in `(estimate from <work> runs of any tool)` or `(estimate from <agent|gate> runs)` when a fallback estimate is used, `waiting for earlier start` (another start asked first), `waiting for release gate` (another gate waits while a release gate waits for `max_gates` or the gate CPU share) and `waiting for a job slot` (an admitted parked start waits for the next free slot). A ticket that cannot start because all job slots are taken is not logged.

`orch status` prints a `Jobs` block after the schedule:

```
Jobs (2 of max_parallel 2 counted, 1 parked; max_gates 1):
  4711-3 ticket app-12 since 09:12
  4711-5 ticket app-9 since 09:20, merge, merging app-9
  4711-7 ticket app-13 since 09:21, parked: waiting for attempt gate capacity since 09:21
Waiting:
  app-13: attempt gate attempt: max_gates 1 reached (est. 1400 MB, 9.6 cores)
  app-14: attempt gate attempt: max_gates 1 reached (est. 1400 MB, 9.6 cores)
```

- **The header** shows the limits of the active profile (`max_parallel`, `max_gates`).
- **The `Jobs` heading counts.** `counted` is the number of jobs that take a slot, out of `max_parallel`; `parked` is the number of jobs that gave their slot back while they wait in admission ([ADR-0098](adr/0098-pool-admission.md) Decision 5, [ADR-0171](adr/0171-status-parked-jobs.md) Decision 2). A parked job does not count against `max_parallel`. A pipeline job takes no slot and is not counted.
- **A `Jobs` line** is the job id (`<orch pid>-<n>`), the kind, the ticket, the time it started and, while a ticket job merges its approved ticket, `merge, merging <ticket>`. It is read from `runs` in `state.json`. Every well-formed `runs` entry is listed, that is an object whose `db` and `tid` are each a string or null, including ticket, merge, summary and pipeline jobs; a malformed entry is not listed. A `running` marker left by an older orch shows as one job named `running`.
- **A parked job** ends with `, parked: <wait> since HH:MM` ([ADR-0171](adr/0171-status-parked-jobs.md) Decisions 1 and 3). A start refused for gate capacity (`max_gates` reached or the gate CPU share) reads `waiting for <kind> gate capacity`; a start refused for another reason shows that reason, for example `parked: memory: need 100 MB, free 50 MB above reserve 512 MB since 09:21`. Any other reason is reduced to its first line and cut to 120 characters; an empty reason reads `waiting`. `HH:MM` is the local time the job parked; it reads `?` when the parked time is missing or cannot be read. The mark comes from the parked row of `<data>/pool.json`, matched by its `job` against the `runs` id of the job. A row without a `job`, or one that is not `parked: true`, marks nothing.
- **A `Waiting` line** is a start that waits in admission: its label (`<ticket>: <stage> gate` or `<ticket>: agent run`), its work (the gate stage or role kind), the reason and, when known, its estimate. It is read from `<data>/pool.json`, which `orch run` rewrites when the list changes. A parked start also has a `Waiting` line.
- **`orch status --json`** prints only the Jobs block, as one indented JSON document ([ADR-0171](adr/0171-status-parked-jobs.md) Decision 4). Its top-level keys are `max_parallel`, `max_gates`, `counted` and `parked` (the numbers of the heading) and `jobs`, one object per listed job with `id`, `kind`, `db`, `tid`, `merging`, `started`, and `parked` (a boolean on every job). A parked job also has `parked_wait` (the wait reason, without the ` since HH:MM` suffix of the text form) and `parked_since` (an ISO 8601 time). `parked_wait` is `null` for a job that is not parked. `parked_since` is `null` for a job that is not parked and also for a parked job whose timestamp is missing or cannot be read. The command reads the same files as the text form and writes nothing.
- **`Jobs: none`** means no recorded job runs (or `orch run` is not running).

`orch status` only reads both files. The `now:` line of the schedule block and the `machine-settings` check also show the limits, for example `now: off (profile off: max_parallel 2; max_gates 1; memory_reserve_mb 512; cpu_target 90 %; gate_cpu_target 60 %)`.

A start on Windows or macOS has no memory reading, so only the count limits and (on macOS) the CPU check apply there.

### Runtime progress and the dispatch queue (ADR-0057)

`orch status` adds an `Activity:` block after `Jobs` when `orch run` has active phases. Each line is indented by two spaces plus two per nesting level and shows `<subject>: <what> since <HH:MM> (<elapsed>)`, followed by `, usually <duration>, expected end <HH:MM>` when a journal estimate exists, or `, no estimate`. With no active phase the block is omitted, preserving idle status output. It reads `<data>/activity.json` only while the recorded process is alive; the file is written by `orch run`, removed when it exits, and is not a `state.json` field.

Long phases announce their start as `<subject>: <what> started (usually <duration>)` when an estimate exists. The innermost active phase on each thread logs a heartbeat every five minutes: `<subject>: <what> still running after <elapsed> (since <HH:MM:SS>, usually <duration>)`, or `no estimate` in place of the estimate. Estimates are medians of up to ten recent matching successful journal entries, and are display-only. Pipeline step starts use `pipeline <db>: <step> started`; release sub-step starts include `pipeline <db>: release: version started`, `release: release gate and changelog on <branch> started`, `release: merge into <branch> started`, `release: tag v<version> started`, and `release: merge back into <branch> started`. Immediately before the release gate, orch sends `pipeline <db>: release <version> started: running the release gate` through the existing `orch pipeline` notification; notification failure is logged and does not change the release outcome.

### `orch queue` (ADR-0057)

`orch queue [--repo DB] [--all] [--json]` is read-only and reports the dispatch order derived from Beads and current state. Each repo section lists `<n>. <id> <role> <tool>: <reasons>`; reasons show an expedite mark when present, the stage, and the row's `bd ready` position. Dispatch and schedule holds are printed before the order, which remains visible. `--repo` limits the report to one configured repo.

`--all` adds `Waiting:` rows for open tickets of that repo's role level that are not in the order. The first applicable reason is used: `label`, `not-open`, `provider-paused`, `sub-tickets`, `change-held`, `plan-running` (detail: the id of the plan or replan ticket whose run created the ticket: a ticket below the run ticket or below the plan's change epic, created since the run started, waits until orch has applied the run's result; the hold is the `plan_holds` section of the state file, written at job start and removed when the result is applied, so it outlives a failed attempt or an open question and lapses only when the run ticket is closed and no job of it runs), or `target-red` from dispatch filtering; `ancestor-running` (detail: the ticket whose job runs; a ticket below it waits for that job, but a merge job never claims the tickets below its queue rows); `wip` with `<w> in review or merge, <n> new running, wip_limit <l>`; `in-progress` with an optional job id; `question` with question id and answerer; `blocked` with blocker ids; or `not-ready` (`not ready in Beads`). These are the JSON reason codes; text renders them as held by label, not open, provider paused, open sub-tickets, change held, created by the running plan or replan, waiting for the running job of an ancestor, target red (a send-back failure also fails on the target branch), `<w> in review or merge, <n> new running, wip_limit <l>`, in progress, waiting for an answer, blocked by, or not ready in Beads.

`--json` prints a versioned document (`"v": 1`) with `held` and per-repo `next` and `waiting` arrays. A next row has `id`, `role`, `tool`, `stage`, boolean `expedited`, and `position`. A waiting row has `id`, `role`, `reason`, and `detail`. `held` is null, a dispatch-pause object (`by`, `until`, `reason`), or `{"schedule":"tickets"}`. The queue is a point-in-time calculation in its own process: in-memory sets of an already running `orch run` are not visible, so the display can briefly differ from what that process would pick. Its `wip` reason counts tickets carrying `awaiting-review` or `ready-to-merge` plus the running new work recorded in `state.json` (the point-in-time caveat applies); the waiting label reasons are `ready-to-merge` and `awaiting-review`.

### Journal fields `peak_rss_mb` and `cpu_s`

Every agent line and every gate line of the run journal (`runs.jsonl`) that orch ran gets two numbers it measures itself (ADR-0046):

- **`peak_rss_mb`:** the largest sum of the resident set sizes of all processes in the run's process group, sampled every 2 s from `/proc/<pid>/stat` and `/proc/<pid>/statm`, in MB, rounded to a whole number. `null` where `/proc` is missing (Windows, macOS).
- **`cpu_s`:** user plus system CPU time of the group's leader and its waited-for descendants, from `os.wait4`, in seconds with one decimal. `null` on Windows and for a run killed before it was reaped.

A reused gate line has neither field (absent, not `null`). A line without them, for example from an older orch, counts as `null`; readers that do not know the fields ignore them. A process that leaves the group (`setsid`, a daemon) is not counted. The fields feed the admission estimates above; `orch metrics` does not show them yet.

### Migration

Nothing to migrate: no `orch.toml` key, state field, result-file field, event or kind is added by ADR-0045. A machine opts in by creating the file. ADR-0046 adds the profile keys `max_parallel`, `max_gates`, `memory_reserve_mb` and `cpu_target`, the state field `runs` and the file `<data>/pool.json`; ADR-0072 adds the `gate_cpu_target` profile key. Without these settings orch runs one job at a time as before. A repo that wants fewer gate workers in a window changes its gate commands to read `ORCH_GATE_WORKERS`, as above. Not BREAKING for `orch.toml` or result files.

## Add a debt detector (built-in, ADR-0166)

A debt detector measures one kind of debt from orch's own data and files it through the one debt path. Plugins cannot add one: the registry is internal, because a detector files tickets and plugin code may not (ADR-0166 Decision 1). Read [Debt detectors](architecture.md#debt-detectors-adr-0166) first; the three built-in detectors are the examples.

1. **The detect function.** In `src/beads_orch/app/debt.py`, write `_detect_<name>(inputs)` that returns a list of `services.debt.Finding`s. A `pass` detector takes `Inputs` (the repo `db`, the journal `lines`, the configuration `cfg`, the entries of its own state `state`, and `now`); a `change-merge` detector takes `ChangeInputs`, which also holds the merged change's epic, name, record and state document. It reads only orch-written data and never raises on a bad entry: a malformed entry is logged and skipped, and an error that escapes is logged once for the repo and detector (REQ-719). For each finding fill `group` (the repo's group is `REPO_GROUP`, `-`; otherwise the part that dedupes, such as a test group or a change epic), `key` (the orch-key, one logical operation, for example `flaky-debt:<db>:<key_part(group)>`), `title`, `measured` and `target` (numbers, or `None`), `rank` (the sort order when the cap holds some back), and either `role` and `priority` (a `ticket` output) or the candidate `text`.
2. **The candidate text.** For a `candidate` output, build the text with `service.candidate_text(detector, target_line, diagnosis, scope, intro, data)`. It raises when the detector, target or intro is more than one line. Put every value from the journal into `data`, never into the fixed parts.
3. **Register it.** Create a module-level `Detector(name, trigger, output, cap, applies, detect, notify)` and add `register_detector(<NAME>)` to `_register_builtins()`. `name` is the label, the state section key (`debt[<name>]`) and the journal `detector`, so pick a short kebab-case slug that no label of [Label reference](reference/labels.md) uses. `trigger` is `pass` (run by `run_pass` after the merge pass) or `change-merge` (run by the subscriber `debt` after a change merge into the base). `output` is `candidate` for an aggregate target (labels `openspec-candidate` and the name, priority 1 or a higher propagated priority, no role) or `ticket` for one fix that reaches its target (labels the name and `role:<role>`, type `bug`). `cap` is the number of new tickets per check and repo; the rest of the findings are held back and found again on a later pass. `applies(cfg, db)` says whether the repo has the detector's key. Set `notify` only with an event of [Notifications](#notifications) that the detector's users want.
4. **Tests.** Test the detect function in `tests/unit` with the journal lines and state as plain dicts, the way `tests/unit/test_debt_service.py` and `tests/unit/test_flaky_debt.py` do. Test the registration, the cap, the state and the journal line in `tests/integration/test_debt_framework.py`, which drives `run_pass` with the fake `bd` and a journal file. `tests/unit/test_debt_boundary.py` keeps the one filing path: it fails when another module passes a debt label to a filing call (`test_req712_one_filing_path`), and its `test_req712_registered_detectors` lists the built-in set, so add the new detector there. A new label needs its row in [Label reference](reference/labels.md); the test `test_req308_labels_match_code` checks it against `app/debt.py`.
5. **Document it.** Add the detector to the table of [Debt detectors](architecture.md#debt-detectors-adr-0166) and to the feature page `docs/guide/how/debt.md`, and name its trigger, output and cap there.

## Notifications

orch sends every notification as a typed **event**. Each event has a group, a title and settings; the settings decide whether it is sent, with which ntfy priority, through which channels and how often.

### The catalogue

| Group | Event | Title |
|---|---|---|
| `action` | `question` | New question for you |
| `action` | `human-task` | Task for you |
| `action` | `needs-human` | Ticket needs you |
| `action` | `ready-to-merge` | Ready to merge |
| `action` | `merge-blocked` | Merge blocked |
| `action` | `merge-blocked-env` | Merge blocked (env) |
| `action` | `approval-void` | Approval void |
| `action` | `provider-paused` | Provider paused |
| `action` | `pipeline-close-check` | Pipeline close needs confirmation |
| `action` | `message` | orch (also `orch notify` and any text without a type) |
| `info` | `pipeline-started` | Pipeline started |
| `info` | `pipeline-finished` | Pipeline finished |
| `info` | `pipeline-step` | Pipeline step (off by default) |
| `info` | `release-started` | Release gate started |
| `info` | `released` | Released |
| `info` | `restarted` | Restarted |
| `info` | `change-merged` | Change merged |
| `info` | `ranking` | Ranking |
| `info` | `batch-chosen` | Batch chosen |
| `info` | `provider-resumed` | Provider resumed |
| `info` | `gate-flaky` | Gate flaky |
| `info` | `flaky-debt` | Flaky debt |

`action` events ask for you; `info` events report finished work and are low priority. Besides the events above, orch now reports runs, releases, change merges and rankings as `info` events.

### Settings

```toml
[notify]
ntfy_url = { secret = "ntfy-url" }
channels = ["ntfy", "hook"]          # default: ["hook"] when a notify hook is registered, else ["ntfy"]

[notify.events.info]                 # a group: action or info
priority = "min"

[notify.events.needs-human]          # one event of the catalogue
priority = "urgent"
channels = ["ntfy"]
repeat_minutes = 60

[notify.events.pipeline-step]
enabled = true
```

`[notify.events.<name>]` takes `<name>` a group or an event, and these keys: `enabled` (boolean), `priority` (`min`, `low`, `default`, `high`, `urgent`), `channels` (a list of channel names) and `repeat_minutes` (an integer 0..10080). An unknown event, key or value is a load error.

**Layers.** The settings of an event are built from the layers below; a later layer overrides a key of an earlier one:

1. the built-in default: enabled (except `pipeline-step`), priority `default` for `action` and `low` for `info`, `repeat_minutes` 0, and the channels of `[notify] channels`;
2. `[notify.events.<group>]` in `orch.toml`;
3. `[notify.events.<event>]` in `orch.toml`;
4. `[profiles.<name>.notify.<group>]` of the active [office-hours profile](#profiles) in `machine.toml`;
5. `[profiles.<name>.notify.<event>]` of the active profile.

A notification that is off is logged as `notify: <event> off (<layer>)`, naming the layer that last set `enabled`.

**`repeat_minutes`.** With a value above 0, a notification of an event for the same subject (a ticket, for instance) is dropped when one was sent within that many minutes (`notify: <event> repeat for <subject> dropped`). It counts only notifications that a channel sent.

**ntfy priority.** The `ntfy` channel sends `min` to `urgent` as the ntfy priorities 1 to 5 in the `Priority` header; `default` (3) sends no header.

**Console fallback.** When no channel sent (none configured, none registered, or each returned false), orch logs the notification to the console as `NOTIFY <title>:` with the text indented.

**Keep today's silence.** Before this change finished work was not announced. To keep that, set:

```toml
[notify.events.info]
enabled = false
```

`orch doctor` (check `config-coverage`) warns about a channel name that no plugin registered.

**Migration: none.** Existing `[notify] ntfy_url`, `ntfy_token` and `notify` hooks work unchanged. **Rollback:** an older orch ignores `[notify] channels`, but refuses `[notify.events]` in `orch.toml` (a table under `[notify]`, ADR-0035) and a `machine.toml` profile with a `notify` table (unknown key); remove both before a rollback.

## Secret keys (ADR-0035)

A secret key is an `orch.toml` key that takes either a literal string or a reference table such as `{ secret = "ntfy-url" }` or `{ secret = "ntfy-token", env = "NTFY_TOKEN" }`. The value comes from the environment first, then from the system keyring (service `[secrets] keyring_service`, default `beads-orch`; the optional extra `beads-orch[keyring]`). Today the keys are `[notify] ntfy_url` and `[notify] ntfy_token`.

A later change adds a key by appending `(section, key)` to `SECRET_KEYS` in `platform/secrets.py`. The load check, `orch secret list` and `check`, the doctor check and the child-environment drop then cover it. Read the value at use, never at load:

```python
secrets.resolve(C.raw[section].get(key), (section, key), C.keyring_service)
```

Plugins do not get references: a plugin reads only literal values and never resolves a secret. `orch secret` (`set`, `check`, `list`, `rm`) is a dispatcher command and is refused inside an agent run.

## Tool keys `agent`, `provider`, `family` and `model` (`[tools.<name>]`)

Besides `cmd`, `add_dir_flag` and `coauthor`, a tool takes four optional keys (ADR-0015, ADR-0016), and the limit `max_parallel` (ADR-0046):

- `agent`: a registered strategy name. Default: `claude-code` when the base name of `cmd[0]` is `claude` or `claude.exe`, else `generic`. The strategy builds the command line (session flags), fixes the environment and classifies runs without a readable result. Set `agent = "generic"` to opt a `claude` tool out of the `claude-code` behaviour.
- `provider`: the name under which tools share a pause. When one tool hits a quota or network failure, all tools of the same provider pause together. Default: `anthropic` for `claude-code`, else the tool's name.
- `family`: the model family, for example `claude`, `gpt` or `qwen`. Default: the strategy's `default_family` (`claude-code` → `claude`, `codex` → `gpt`), else unset.
- `model`: the model name, for example `opus`. No default.
- `max_parallel`: agent runs of this tool at once in `orch run` (ADR-0046), an integer ≥ 1 (not a boolean); default: no limit. An agent run over the limit waits inside its job (`<ticket>: agent run waits: tool <name> at max_parallel <n>`). Set it where the tool's account limits concurrent runs; the account is shared by every machine of the workspace, so the key lives in `orch.toml`, not in a [machine profile](#parallel-runs-max_parallel-max_gates-memory_reserve_mb-cpu_target-gate_cpu_target-adr-0046). Any other value stops `orch run` with `orch.toml: tools.<name>.max_parallel must be an integer of at least 1, got <value>` (exit 2); a reload with a bad value logs the error and keeps the old config.

`family` and `model` are informational, with one exception: a review role with `cross_family = true` uses the family to prefer a reviewer of another family (see [Cross-family reviews](#cross-family-reviews-cross_family-adr-0027)). Otherwise no dispatch decision depends on them (tool choice, pauses, retries and merges ignore them). Both also appear in the role catalog `$ROLES`. They appear in the start line `starting <tool> [<family>/<model>] (session <uuid>)` and in the `Tools:` block of `orch status`, one line per tool with the columns name, agent, provider, family, model (`-` when unset) and `paused` while its provider is paused:

```
Tools:
  claude-opus  claude-code  anthropic  claude  opus  paused
  codex  codex  openai  gpt  -
```

```toml
[tools.claude-sonnet]
cmd = ["claude", "-p", "{prompt}", "--model", "sonnet"]
agent = "claude-code"     # the default for a claude program
provider = "anthropic"    # the default for claude-code
family = "claude"         # the default for claude-code; informational
model = "sonnet"          # informational
# max_parallel = 2        # agent runs of this tool at once; default: no limit
```

### The `codex` strategy and its trust model (ADR-0016)

The built-in `codex` strategy is the default for a tool whose `cmd[0]` has the base name `codex` or `codex.exe`. Its provider is `openai` and its family `gpt`. It has no sessions: a continuation is a fresh run with `## Previous run` in the prompt. Its only message pattern is the observed codex out-of-credits line, `ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to continue.`, as the last meaningful line of stdout or of stderr once codex hook-trace lines (`hook: <Event>[ Completed]`) and codex's exact `tokens used` footer (a count line after it) are ignored (ADR-0100); it counts as `quota` and pauses `openai` with the default pause (ADR-0100). Any other codex limit or network message counts as an `agent` failure until its literal is observed and added to `CODEX_QUOTA_LITERALS`. Set `agent = "generic"` (and `provider`) to keep the old behaviour (strategy `generic`, provider = the tool's name).

The bundled templates run `cmd = ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]` and need **codex-cli 0.160 or later** (it removed `--full-auto`). Trust model: codex runs without its own OS sandbox and without approval prompts. Its isolation is the same as that of the Claude tools: the ticket's git worktree, the scrubbed agent environment and the refusal guard (ADR-0007), and the deployment assumption that the dispatcher runs in a container or VM with only the workspace mounted. Workspaces with the old command `codex exec --full-auto {prompt}` replace it with the command above.

Load errors (exit code 2 at start; a reload keeps the previous configuration):
- an unknown `agent` name (after plugins are loaded);
- a non-string `agent` or `provider`;
- a non-string or empty `family` or `model`;
- a `coauthor` that is not a string, or contains a control character or line break (ADR-0027). `coauthor` is the text of the `Co-Authored-By:` trailer of the work commits the tool makes and of the `Reviewed-by:` trailer of a ticket merge it approved as reviewer; an empty `coauthor` means no trailer;
- a session flag (`--session-id`, `--resume`, `-r`, `--continue`, `-c`) in the `cmd` of a `claude-code` tool: orch passes these itself;
- `resume` or `--last` as an element of the `cmd` of a `codex` tool: codex would resume the most recent session on the machine, possibly a human's.

## Model tiers (`tier`, `capabilities`, `needs`, ADR-0088)

A tool can say which model class it is, and a role can ask for a class instead of listing tools. All four keys are optional; without them nothing changes (ADR-0016 and ADR-0027 stay as described above).

- `[tools.<t>] tier`: `small`, `standard` or `frontier` (in that order), for example Haiku, Sonnet and Opus class, or a local model as `small`.
- `[tools.<t>] capabilities`: a list of up to 16 distinct tokens (`^[a-z][a-z0-9-]{0,31}$`), for example `["read-only"]`. orch gives no token a meaning. **A capability must describe the tool's `cmd`, which orch does not check** (R-186): a tool marked `read-only` whose `cmd` can edit files is still derived for roles that need `read-only`. Only the trusted scopes (`orch.toml`) can set these keys.
- `[roles.<r>] tier`: the class the role needs.
- `[roles.<r>] needs`: capability tokens a tool must all have. `needs` without `tier` is an error.

A tool meets the need when it has a `tier` equal to the role's (for a `review` role: equal or higher) and every token of `needs`.

```toml
[tools.claude-sonnet]
cmd = ["claude", "-p", "{prompt}", "--model", "sonnet"]
tier = "standard"

[tools.claude-opus-readonly]
cmd = ["claude", "-p", "{prompt}", "--model", "opus",
       "--permission-mode", "acceptEdits", "--allowedTools", "Read,Glob,Grep,Write",
       "--disallowedTools", "Bash,Edit,NotebookEdit"]
tier = "frontier"
capabilities = ["read-only"]

[roles.review]
kind = "review"
tier = "standard"
needs = ["read-only"]
cross_family = true
```

**The derived list.** For a role with `tier`, `config.role_tools(rc, cfg)` is the listed tools (`tool` or `tools`) in their order, then every other tool that meets the need in `[tools]` order. Listed tools are the preference: they come first and must meet the need themselves (else the load fails). For a `review` role the list is then sorted by tier, lowest first, so a review does not spend a frontier model when a standard one is free. A derived tool is skipped while its program is not on `PATH` (a local model whose CLI is not installed); a listed tool is never skipped, so it fails as before. Nothing is cached: an installed program counts at the next choice. Other roles take exactly their tier; when all its tools are paused the ticket waits, and `escalate_to` is the way to a larger model.

**The review floor.** A review of a role with `tier` runs at the tier of the tool that did the implementation, or higher (never below the role's tier). Within that, orch takes the first free tool of the first non-empty group: the review ticket's own last tool; the floor tier or higher on another family (with `cross_family = true`); the floor tier or higher; any tool. A review is never held. When the chosen tool is below the floor or in the avoided family, orch logs `<rid>: no <role> tool <reason> available, using <tool>`, with `<reason>` one of `outside family <f> at tier <floor> or higher`, `at tier <floor> or higher` or `outside family <f>`. The start line names the tier, and `$ROLES` shows `tier <t>`, `needs` and the usable tools of such a role.

**Doctor.** The `programs` check keeps failing for every missing explicitly listed program (`tool`/`tools`), as before, even when another matching derived tool resolves. For a role with `tier` it additionally warns for each derived tool whose program is missing (skipped while missing), and fails when no tool of that role resolves; a failure stops the `orch run` preflight. The `role-catalog` check warns when a review role with `tier` and `cross_family = true` has no tool of another family at the implementer's tier or higher for a work role that uses it (it never fails). `config-coverage` reports the `model-tiers` feature when tools set `tier` and no role does.

**Moving a role from `tools` to `tier`.** Set `tier` on each tool, then replace the role's `tools` list by `tier` (and `needs`). Keep a tool in `tools` to make it the first choice. Adding a model is then one tool entry with its `tier`.

## 1. New roles (configuration only)

A role is a `[roles.<name>]` table in `orch.toml` with these keys:
- `level` (`system`/`repo`)
- `kind` (a processor)
- `tool` or `tools` (exclusive, see below)
- `prompt`
- optional: `reference` (`system`, `all`, `none`), `notes`, `review_role`, `escalate_to`, `run_tests`, `question_triage` (see [Question triage](#question-triage-adr-0037)), `needs_human_triage` (see [Needs-human triage](#needs-human-triage-adr-0048))
- optional, for the role catalog (ADR-0027): `description` (a string of 1 to 500 characters without control characters or line breaks; default: the built-in text of `arch`, `security-arch`, `impl-simple`, `impl-complex`, `impl-codex`, `test` and `plan`, else the role is not listed), `plannable` (boolean, default `true`; `false` keeps the role out of `$ROLES`) and `cross_family` (boolean, only on kind `review`)

A docs-writer role, for example, is a `work` kind with its own prompt:

```toml
[roles.docs-writer]
level = "repo"
kind = "work"
tool = "claude-sonnet"
prompt = "docs-writer.md"
notes = "docs-writer"
review_role = "review"
description = "User and developer documentation, no code changes."
```

Planners only create tickets for roles they know about. The bundled `planner.md` and `replanner.md` list them through `$ROLES` (see [The role catalog](#the-role-catalog-adr-0027)), so give the new role a `description`; with a copy of either prompt that does not use `$ROLES`, mention the role in your copy instead.

The role `summary` (kind `summary`, ADR-0024) is special: its name is reserved, `level` is ignored, it takes read-only tools only, and the loop runs it, not a ticket label. See [The review summary](#the-review-summary-rolessummary).

The kind `rank` (ADR-0025) is configured as a role too: it takes read-only tools only and the system repo's level, see [Candidate ranking](#candidate-ranking-candidates-rolesrank).

The role `propose` (ADR-0026) is an ordinary `work` role with the prompt `proposer.md`; the change pipeline creates its tickets, see [propose, approve-proposal and plan](#propose-approve-proposal-and-plan).

### Question triage (ADR-0037)

`question_triage = "<answer role>"` on a role of kind `work` sends the role's questions to the human through an answer role first:

```toml
[roles.impl-simple]
# ...
question_triage = "answer-opus"    # a role of kind "answer" with the same level
```

- The key is optional. A missing or empty value means off, with today's behaviour.
- It is allowed only on roles of kind `work`, and it must name a role of kind `answer` with the same `level`. A wrong value is a configuration error that names `roles.<name>` and `question_triage`.
- A question with `--answerer human` from a ticket of that role goes to the named answer role, which answers it or escalates it to the human with a reason. A literal repeat of an answered question on the same ticket is answered from the earlier answer without an agent run. The order is in the Repeated questions section of [architecture.md](architecture.md#send-backs-and-the-four-bounds).
- Leave it off `arch`, `security-arch` and `propose`: their human questions are architecture, product and risk-acceptance decisions.
- Audit what was answered without you with `orch questions --triaged` (all of them) and the `Answered without you:` section of `orch status` (while the blocked ticket is open).

#### Needs-human triage (ADR-0048)

`needs_human_triage = true` on the same role also sends its limit stops (too many failed attempts, too many review rounds) to the `question_triage` answer role before the ticket gets `needs-human`:

```toml
[roles.impl-simple]
# ...
question_triage = "answer-opus"
needs_human_triage = true          # needs question_triage on the same role
```

- The key is optional; missing or `false` means off. It must be `true` or `false`, is allowed only on roles of kind `work`, and needs a non-empty `question_triage` on the same role. A wrong value is a configuration error that names `roles.<name>` and `needs_human_triage`.
- At a limit stop, orch asks the answer role a fixed question with the ticket's findings or last two failed attempts as context. An answer resets only the counter that was hit and the ticket runs again with the answer as a hint; an escalation or a failed answer run sets `needs-human` with the reason `<why>; triage: <reason>`. Each ticket gets at most one triage per cause; the next stop of that cause goes to you with `(after triage <qid>)`. The flow is in [architecture.md](architecture.md#send-backs-and-the-four-bounds).
- Leave it off `arch`, `security-arch` and `propose`, as for `question_triage`. Audit cleared stops with `orch questions --triaged`.

### The role catalog (ADR-0027)

The planner and replanner learn the workspace's roles from the placeholder `$ROLES` (rules in [Custom prompts](#2-custom-prompts)). orch builds it at every render of a prompt that uses it, from `orch.toml` only, one line per role:

```
- `role:impl-simple` – Small, fully specified changes: … (tools: claude-sonnet (claude, sonnet), qwen)
```

- **`description`** is the line's text. The roles `arch`, `security-arch`, `impl-simple`, `impl-complex`, `impl-codex`, `test` and `plan` have a built-in text; a configured `description` replaces it. Any other `work` or `plan` role without a `description` is left out of the catalog, and `orch doctor` warns about it (`role-catalog`).
- **`plannable = false`** keeps a role out of the catalog, for example a role meant only as an `escalate_to` target or for hand-made tickets.
- A tool counts as available when it has no `cmd` or its program is found on `PATH` (the same test as the doctor check `programs`; nothing is run). A paused provider does not remove a role.

`plannable` and the catalog are advice and do not stop an agent from labelling a ticket with any role: a planner that writes another `role:` label still gets that ticket dispatched under that role, and plan review, the reviews, the gates and the approval rules apply as for any ticket.

### Cross-family reviews (`cross_family`, ADR-0027)

A review role (kind `review`) with `cross_family = true` prefers a reviewer of another model family than the implementer. Before each review run orch picks the tool in this order:

1. the review ticket's own last tool, while it is in the role's list and its provider is not paused, whatever its family (a continuation resumes);
2. the first listed tool whose provider is not paused and whose family differs from the family of the tool that last ran the implementation ticket;
3. otherwise the first listed tool whose provider is not paused, logged as `<rid>: no <role> tool outside family <f> available, using <tool>`.

The family is the tool's `family`, else its strategy's default family, else its provider. When orch does not know the implementer's tool (lost state, a review ticket made by hand, a tool removed from `orch.toml`), step 2 is skipped.

```toml
[roles.review]
level = "repo"
kind = "review"
tools = ["claude-opus", "codex"]   # list tools of more than one family
prompt = "reviewer.md"
cross_family = true
```

`cross_family` is a preference and not a guarantee: a review runs in the implementer's family when no other is available, and continues there for its later runs while that tool's provider is free. A review is never held for lack of another family. A `security-sensitive` ticket's review runs under `security_review_role`, so set `cross_family` on that role too if you want it there.

Alternatives to a read-only review tool must be read-only: every tool a review role lists gets the same diff and the same rights, so a second-family tool must not be able to write where the first could not.

**Recording the reviewer.** After every review run with a valid result orch appends a note to the review ticket, `Reviewed with <tool> (family <f>, model <m>)` (unknown parts left out). When the review approves, the merge commit of the ticket's branch (into the base branch or the change's integration branch) ends with a `Reviewed-by:` trailer taken from the reviewing tool's `coauthor`; a tool without `coauthor` adds none. The change merge carries the same trailer, taken from the `review_tool` recorded for the change's epic ticket (none when the epic has no `review_tool` or the tool has no `coauthor`). The release merges carry no `Reviewed-by:` trailer. The trailer text comes from `orch.toml` only; a `Reviewed-by:` line in a ticket, a review or agent output never reaches the merge commit.

**Doctor checks.** Two built-in `orch doctor` checks look at roles. Both only warn (`orch doctor` still exits 0) and write nothing:

- `role-escalation` warns when a role's `escalate_to` names a role with the same tools (same order), the same `prompt` and the same `notes` (unset and `""` count as equal): `escalation from <a> to <b> is only a retry: same tools, prompt and notes`. Give the target another tool, prompt or notes, or change `escalate_to`.
- `role-catalog` warns about a plannable `work` or `plan` role of a repo's level without a description (`role <r> is plannable but has no description; the planner prompts leave it out`) and about a `cross_family` review role whose tools all have the same family (`review role <r> has cross_family = true, but all its tools are of family <f>`).

`config-coverage` reports opt-in features that `orch.toml` does not set up. A missing feature is reported as `<name> (since <since>) is not set up: <summary>`, with a hint to add one of its keys and see its documentation; a feature-specific problem is reported as `<name>: <problem>`, with a documentation hint. The check only warns and never makes `orch doctor` fail. Its built-in features are candidate ranking, the change pipeline, the `follow-up` step, gate scopes and notifications.

**Validation** (exit code 2 at start; a reload keeps the previous configuration):

- `description` that is not a string of 1 to 500 characters, or contains a control character or line break;
- `plannable` or `cross_family` that is not `true` or `false`;
- `cross_family` (even `false`) on a role whose `kind` is not `"review"`, including a role without `kind`.

**Migration.** Nothing to do: without the new keys the built-in roles render with the built-in texts and reviews pick tools as before. Add `description` to your other `work` and `plan` roles to list them; add tools of another family and `cross_family = true` to a review role, and a `coauthor` to each of its tools, to opt in. A copy of `planner.md` or `replanner.md` in `prompts_dir` keeps its own list until you add `$ROLES`. Older versions ignore the new keys.

### Tool lists (`tools`, ADR-0016)

Instead of one `tool`, a role may list equivalent tools, preferred first. `tool = "x"` means `tools = ["x"]`.

```toml
[roles.impl-complex]
level = "repo"
kind = "work"
tools = ["claude-opus", "codex"]   # alternatives on the same tier, preferred first
prompt = "worker.md"
```

Load errors (exit code 2 at start; a reload keeps the previous configuration):
- a role sets both `tool` and `tools`;
- `tools` is not a list, is empty, or has an element that is not a non-empty string;
- an element names a tool that is not defined in `[tools]`;
- an element appears twice.

**Selection rule.** Before each agent run orch picks the tool: the ticket's last tool if it is listed and its provider is not paused; otherwise the first listed tool whose provider is not paused; otherwise none, and the ticket waits. A ticket therefore stays on its tool until that tool's provider pauses.

- **Switch:** when the chosen tool differs from the ticket's last one, orch logs `<tid>: switching <old> → <new>` and starts a fresh run (no session resume) in the same worktree. A switch counts no attempt.
- **Waiting:** a ticket waits only when every listed tool's provider is paused. The log line is `waiting for <p1> until <HH:MM>, <p2> until <HH:MM>`; without any usable tool a run logs `<tid>: no available tool for role <role>` and reopens the ticket without an attempt.
- **Trailer:** the commit's `Co-Authored-By` trailer comes from the `coauthor` of the tool that ran; a ticket or change merge after an approving review carries the reviewing tool's `coauthor` as `Reviewed-by:` (see [Cross-family reviews](#cross-family-reviews-cross_family-adr-0027)).
- **Preflight** checks every listed tool.
- **`escalate_to` stays role-level:** escalation moves to another role (tier); the list holds alternatives on the same tier.

Security: list only tools with the same capabilities and data permissions; alternatives to a read-only tool must be read-only.

## 2. Custom prompts

Set `[workspace] prompts_dir = "orch-prompts"`, then run `orch prompts --copy worker.md` (or `all`) and edit the copies. A prompt in `prompts_dir` overrides the bundled one of the same name; new names are simply new prompts.

The OpenSpec agent context printed by `orch spec-context --format openspec` comes from the bundled `openspec-config.yaml`; a file of that name in `prompts_dir` replaces it (see [Specs](specs.md#agent-instructions)).
Two placeholders of the bundled `openspec-config.yaml` and `constitution.md` (the Spec Kit constitution of `orch spec-context --format speckit`) describe the optional schema folder: `$SCHEMAS_CLAUSE` (in `openspec-config.yaml`, ` and the schemas in <schemas_dir>`, empty without `schemas_dir`) and `$FORMATS_SENTENCE` (in `constitution.md`, `Interchange formats live in <schemas_dir> with examples`, or `Interchange formats come with examples` without it). `$SCHEMAS_DIR` is still filled, with `(none)` when `schemas_dir` is unset. Both templates also take `$REPO`, `$ADR_DIR`, `$SECURITY_DIR`, `$GATE` and `$SYSTEM_REPO`, and `openspec-config.yaml` takes `$BASE`; see [ADR-0114](adr/0114-spec-context-placeholders.md).

Skills work the same way: set `[workspace] skills_dir = "skills"` and put `<name>/SKILL.md` there. A skill of a bundled name replaces the bundled one, any other name adds a skill. `orch skills list` shows the resolved set with its source, `orch doctor` warns when an override differs from the bundled skill, and `orch skills install` writes the resolved skills (see [Skills](guide/skills.md)).

Use `orch prompts show <role> [--repo DB]` to print the prompt parts for a role, or `orch prompts show --ticket ID` to see the prompt the ticket's next run gets. `--ticket` covers roles of kind `work`, `plan` and `replan`; `--repo DB` can also be supplied with `--ticket` to check that repo matches. Each part starts with a numbered header such as `── 1. bundled prompts/worker.md ──`; a `placeholders:` line lists values for that part when present, and each prompt line is prefixed with `│ `. Untrusted text is cleaned before display. Part sources identify the bundled prompt and orch version, a `prompts_dir` copy (labelled same as or different from the bundled prompt), role notes, spec input, ticket and ticket notes, `state.json` answers/findings/history, project decisions, `bd memories`, and earlier-attempt git refs. The final `run time:` line lists runtime-only placeholders used by the displayed prompt, or `(none)`; these are `$BRANCH`, `$RESULT_PATH`, `$REFERENCE`, `$SNAPSHOT` and `$SYSTEM_DIR`. Add `--json` for the parts as one JSON document. The command is read-only.

A prompt copied into `prompts_dir` does not receive later bundled prompt changes. `orch doctor` warns when a copy differs from its bundled prompt; review the copy and update it if you want the bundled changes.

**Migration: none.**

Prompts are `string.Template` texts. Placeholders:

| Placeholder | Value |
|---|---|
| `$TICKET`, `$EPIC`, `$BRANCH`, `$REVIEW` | the ticket, its epic, the worktree branch, the review ticket |
| `$GATE_RESULT` | review prompts only: orch's attempt-gate result for the reviewed ticket (command, short commit, passed directly or on rerun), or that no gate ran |
| `$REPO`, `$BASE`, `$LEVEL` | the ticket's database, the ticket's base (the change's integration branch for a ticket of an integration change, else the repo's base branch), `system`/`repo` |
| `$ORCH` | `orch-agent`, the command agents use to call back (`ask`, `backlog`, `ids`, `result`); see Agent environment |
| `$RESULT_FILE` | the result file name (in the working directory) |
| `$RESULT_PATH` | the absolute path of the run's result file, the same value as `ORCH_RESULT_FILE`; chosen by orch from the run's working directory |
| `$ADR_DIR`, `$SECURITY_DIR`, `$SCHEMAS_DIR`, `$CHANGELOG` | repo paths from `orch.toml`; `$CHANGELOG` is this ticket's fragment path |
| `$GATE_SETUP` | the repo's `gate_setup` from `orch.toml` (operator configuration, like the gate command), `(none)` when unset; the worker and tester prompts tell agents to run it in the same shell before the gate command, as the gate does |
| `$SYSTEM_REPO`, `$SYSTEM_DIR`, `$SYS_ADR`, `$SYS_SECURITY`, `$SYS_CONTRACTS` | system repo name, snapshot path and paths |
| `$ROLES` | the roles a planner may use at the ticket's level, one line per role in the order of `[roles]`, joined by newlines: ``- `role:<name>` – <description> (tools: <tool> (<family>, <model>), …)``. Only roles with a description, kind `work` or `plan`, not `plannable = false`, not a pipeline's `propose_role`, and at least one available tool (no `cmd`, or its program resolves) are listed; family and model appear only when set. Without any such role: `- (no plannable roles configured)`. Computed only when the prompt uses it, never cached |
| `$REFERENCE`, `$REPOS`, `$SNAPSHOT` | read-only directories, the repo overview, the snapshot root |

The ticket section of every role's prompt (`app.agents.ticket_context`) holds the title and description, then, when the ticket's own notes field is not empty, `## Ticket notes` with that text, then answered questions, findings, earlier attempts, decisions and memories. Notes of the parent, epic or change ticket and `bd` comments are not added.

**Prompt parts and the budget ([ADR-0107](adr/0107-prompt-budget.md)).** A prompt is a list of parts, each with a kind; a prompt override and a plugin see these kinds. The prompt sent is their concatenation, cut to the run's budget (see "Prompt budget" in [architecture.md](architecture.md#prompt-budget)). `orch prompts show` prints `<bytes> B, ~<tokens> tok` per part and, for a cut part, `cut from <orig> B`; its last line shows the budget, the tool, its `context_tokens` and the share. `--tool T` picks one of the role's tools and `--json` adds `bytes`, `tokens`, `cut` and `budget`. The journal line of an agent run carries `prompt` (`bytes`, `tokens`, `budget`, `context_tokens`, `cut`). The budget shown and journaled is the argv-clamped one for argv tools (REQ-657).

| Kind | Content | Cut | Default cap (tokens) | Keeps |
|---|---|---|---|---|
| `role-prompt` | the bundled or overriding prompt | never | | |
| `role-notes` | the repo's role notes | yes | 2 000 | start |
| `ticket` | title and description | never | | |
| `gate-command` | the ticket's gate command: metadata `test` (ADR-0181), shown as the one line under `## Gate command`, without a prefix | never | | |
| `ticket-notes` | the ticket's notes field | yes | 1 500 | end (newest) |
| `answers` | answered questions | yes | 3 000 | end (newest) |
| `findings` | findings to address | yes | 2 500 | start (newest) |
| `history` | the last history entries | yes | 1 000 | end (newest) |
| `change-tickets` | open tickets of the change | yes | 1 500 | start |
| `spec` | spec input of a planner | yes | 4 000 | start |
| `decisions` | project decisions | yes | 3 000 | start |
| `memory` | `bd memories` | yes | 1 500 | start |
| `earlier-attempt` | git refs of earlier attempts | never | | |

The review and answer prompts are built from the same parts; their core parts, which are never cut, are `merge-resolution` (the merge resolution text) and `question` (the question and the ticket it blocks). The caps are keys of `[repos.<db>.prompt_caps]`, each 100 to 100 000. A cut part starts with an orch-written marker line; text inside it stays untrusted data.

`proposer.md` (the change proposer of the change pipeline) uses only the placeholders of `worker.md`; the batch's candidates are in its ticket text.

`ranker.md` (the candidate ranker, kind `rank`, final step), `ranker-shortlist.md` (the shortlister, first line `You are the **candidate shortlister** of this workspace (ticket $TICKET).`) and `ranker-bugs.md` (the bug folder, bug step, first line `You are the **bug folder** of this workspace (ticket $TICKET).`) add `$RANK_INPUT`, the step's input as one JSON document (candidate summaries and their context, the compact candidate rows, or the candidate index and the bug rows), and `$RANK_DETAILS`, the absolute path of the folder with one detail file per candidate; see [The prompts, `$RANK_INPUT` and `$RANK_DETAILS`](#the-prompts-rank_input-and-rank_details).

`summary.md` (the review summary role) adds six placeholders, filled by orch from git and Beads and cleaned and cut: `$UNIT` (the ticket, or the change's epic), `$UNIT_KIND` (`Ticket` or `Change`), `$UNIT_TICKETS` (one `- <id>: <title>` line per ticket, at most 50), `$DIFF_STAT` (the diffstat of `$BASE...$BRANCH`, cut at 8000 characters), `$DIFF` (the diff, cut at 60000 characters) and `$DECISION` (the score and rules line). Its first line, `You are the **change summarizer**`, is how the fake agent recognises the role.

Some bundled prompts are fragments rather than role prompts:
- `openspec-input.md` and `spec-kit-input.md` are appended to planner prompts when a ticket's `Spec:` line points to a folder of that format. Placeholders: `$SPEC`, `$SPEC_REF`, `$SPEC_FILES`, `$SPEC_TASKS`, `$SCHEMAS_DIR`, and for OpenSpec also `$LIVING`.
- `spec-delta.md` is added when the folder was planned before. Placeholders: `$ADDED`, `$CHANGED`, `$REMOVED`, `$TICKETS`, `$DIFF`, `$COMMIT`.
- `constitution.md` is the template for `orch spec-context --format speckit`.

All of them can be overridden like any other prompt (docs/specs.md). A new spec format is an adapter module with `MARKER`, `title()`, `tasks()` and `prompt_section()`, registered in `specs.FORMATS`.

Project-specific rules belong in the project repo (`role_notes_dir`, e.g. `docs/agents/<notes>.md`). They are appended to the prompt and reviewed with the project.

## Agent environment

Agents run in a scrubbed environment and call orch back through a generated wrapper, `orch-agent` (ADR-0007).

**Variables orch sets:**
- `ORCH_DB`, `ORCH_TICKET` and `BEADS_DIR`: the ticket's database, the ticket and the Beads directory.
- `ORCH_AGENT_CONFIG`: how `orch-agent` finds its run.
- `ORCH_RUN_ID`: identifies the run.
- `ORCH_RESULT_FILE`: the absolute path of the result file orch reads after the run (`<run directory>/.orch-result.json`). `orch-agent result` writes there from any working directory. orch never reads the variable back.
- `PATH`, with `<data_dir>/bin` first.
- `TMPDIR`, `TEMP` and `TMP`: the run's own temp dir below `[workspace] temp_root`, shared with its continuation run and removed afterwards ([Per-run temp dirs](#per-run-temp-dirs-workspace-temp_root-adr-0042)). The agent's own test runs inherit it.
- `COLUMNS=200` and `LINES=50`: fixed so width-dependent output (argparse help, etc.) does not depend on the terminal orch runs in.

**Variables orch scrubs:** `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME` and `PYTHONPATH` are removed, and so are `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `CONTAINER_HOST`, `CONTAINER_CONNECTION` and `CONTAINER_SSHKEY` ([Container engine](#container-engine-containers-adr-0083)). The interpreter's scripts directory (and the active venv's `bin`) is removed from `PATH`. An agent therefore neither sees the `orch.toml` path nor gets orch's Python environment.

**The wrapper:** `<data_dir>/bin/orch-agent` is rewritten at every `orch run` start. It pins the package import path (`PYTHONPATH`) for its own process only, so the agent environment itself keeps no `PYTHONPATH`. It offers `ask`, `backlog`, `ids` and `result`. Outside an agent run, `orch-agent` exits with a message pointing to `orch ask` and `orch backlog`. `ask` and `backlog` are idempotent: a replayed call with identical values reuses the existing open question or finding.

**Refused commands:** inside an agent run against the same `orch.toml`, the dispatcher commands `run`, `plan`, `approve`, `answer`, `notify` and `secret` (every action) refuse to act, and so do the writing actions of `orch candidates` (`rank`, `accept`, `pin`) and `orch pipeline` (`start`, `pause`, `resume`, `skip`).

**Migration:** agents no longer get `ORCH_CONFIG`. Custom prompt lines such as `$ORCH ask ...` and `$ORCH backlog ...` keep working. Prompts that hard-code `python -m beads_orch` still work but reveal the install; use `$ORCH` instead.

### orch-agent result

Agents write their result file with `orch-agent result`. There are two forms. With a JSON object on stdin (used when stdin is not a terminal and `--status` is absent):

```sh
orch-agent result <<'EOF'
{"status": "done", "summary": "Added the parser and two tests"}
EOF
```

or with options, for a status and an optional summary only:

```sh
orch-agent result --status done --summary "Added the parser and two tests"
```

- **Where:** `.orch-result.json` at the git top level of the current directory, or in the current directory outside a git work tree.
- **Validation:** the input must be one JSON object with a string `status`. Invalid input exits non-zero (exit code 2) with the line, column and an excerpt of the error, and writes nothing.
- **Replace, not append:** every call atomically replaces the file, so repeating it (a replayed run) gives the same result.
- **Without a shell:** use `orch-agent result` first, because it checks the JSON. An agent that cannot run shell commands (for example the read-only tool the template gives the answerer) writes the same JSON object with its file-writing tool directly to `$RESULT_PATH`, in one write and without temporary copies. The bundled answerer prompt leads with the file tool for that reason; the other result-writing prompts name it as a fallback. orch reads either file the same way: as untrusted JSON, known fields only (REQ-18), and an unreadable file gets one repair run. The path is orch's own value (from the run's working directory), never taken from ticket text. The continuation and repair messages name both ways and the path.
- **Hand-written files:** custom prompts may still write `$RESULT_FILE` or `$RESULT_PATH` by hand. If orch cannot read such a file, it logs `result file invalid: …` with the reason instead of a generic "agent run failed". `$RESULT_PATH` has no default: a custom prompt rendered by a custom call path keeps it literal.
- **Migration:** additive. Custom prompts keep `$RESULT_FILE` and `$ORCH result`; users of `orch prompts --copy` can add the file-tool fallback sentence using `$RESULT_PATH`.
- **Fields:** the other result fields (for example the answerer's `option`, `answer`, `general`, `escalate`, `reason`, the optional `depends_on` (ticket ids the blocked ticket waits for, ADR-0096) and the optional `test_commands` of plan and replan results, see [Result file](reference/result-file.md#test_commands)) and the review's optional `checklist` and per-finding `late` (see [Result file](reference/result-file.md#checklist-and-late-reviews)) are described by each role's prompt; the answerer result carries `"status": "done"`.

### Allocating sequential ids (ADR-0051, ADR-0055)

Use `orch ids <prefix> [--count <n>] [--repo <db>]` to reserve ids for a human, or `orch-agent ids <prefix> [--count <n>]` from an agent run. Prefixes match `[A-Z]{1,8}-?`; `--count` is 1–20 and defaults to 1. `orch ids` defaults to the only configured repo and accepts `--repo` when the workspace has more than one repo. The agent command uses the run's repo and ticket as the reservation owner.

The command scans every local branch (`refs/heads/*`) in the configured `adr_dir`, and `security_dir`; for `ADR-`, ADR file names in `adr_dir` count too. Only numbers with one to six digits count. Ids found on branches and live reservations count upwards from 0 until the first number more than 100 above the previous one; for example, `REQ-999999` in a document is ignored when it is beyond that gap. A printed id never equals an id found on a branch. Padding follows the highest counted id, except `ADR-` ids start at `0001`. Each printed id is reserved in the `ids` section of `state.json` until the counted ids on the base branch reach it. A workspace whose ids start above 100 gets low ids first. Bad input or a repo without id paths exits 2; git or lock failures exit 1. There is no `orch.toml` key to configure.

The bundled prompts reserve ids before writing ADR, requirement, risk or other sequential ids. Workspaces with custom prompts (including prompts copied with `orch prompts --copy`) should add the same rule: call `$ORCH ids <prefix> [--count <n>]` when ids are needed, and use the returned ids rather than choosing numbers from the current branch.

### Security requirements folder layout and `$SECURITY_REQS` (ADR-0177)

A repo keeps its security requirements in one of two layouts below its `security_dir`. There is no `orch.toml` key for it: orch detects the layout from the checkout it reads.

- **Folder layout:** `<security_dir>/requirements/REQ-<n>.md` holds one requirement each, with a title line `# REQ-<n>: <title>`, header lines (`- Class: security|functional`, `- Risks: R-…`, `- Blocks release: yes|no`, and where known `- Spec`, `- Moving` (functional only), `- ADR`, `- System requirement`), a `## Requirement` section and one `- (<letter>) …` item per security test case. `<security_dir>/requirements/README.md` is the register: one line `| REQ-<n> | <class> | <where> |` per id, generated by `orch reqs index --write`. A `spec`, `merged` or `obsolete` id has a register line and no file. Prose outside the requirements goes to `<security_dir>/requirements/notes/` (`history.md` for the moved prose; a later derivation or mapping gets its own note file).
- **Single-file layout:** `<security_dir>/security-requirements.md` holds the index and the REQ table, as before. It stays valid until the repo migrates.

Orch decides the layout by one rule: the folder layout is in use when `requirements/README.md` exists in the checkout; otherwise the single-file layout is.

The prompt variable **`$SECURITY_REQS`** names the requirement files the agent reads and writes for the repo. The bundled tester, planner and security-architect prompts use it. It renders as `<security_dir>/requirements/README.md` (register) and `<security_dir>/requirements/REQ-<n>.md` in the folder layout, and as `<security_dir>/security-requirements.md` in the single-file layout. A custom prompt that names `security-requirements.md` directly keeps working only in the single-file layout; move it to `$SECURITY_REQS` when the repo migrates.

**Migrating another workspace.** The command `orch reqs` reads, checks and splits these files; it never commits and makes no `bd` call. Its actions are `index` (`--write` regenerates the register, `--check` exits 1 and prints each problem), `show <id>`, `list [--class CLASS] [--grep TEXT]` and `split [--force]`. To move a repo from the single file to the folder:

1. Run `orch reqs split --repo <db>` (or `--dir <security_dir>` for a directory outside a workspace). It writes `requirements/` only when every word of each row and of the prose is kept; any difference stops it with nothing written. It refuses an existing folder unless you pass `--force`.
2. Run `orch reqs index --check --repo <db>` (or `--dir <security_dir>`, the same selection as step 1) and fix what it reports, then regenerate the register with `orch reqs index --write --repo <db>` (or `--dir <security_dir>`) if it still differs.
3. Review the diff and commit it as any other change. Do this only when no change in flight still edits the single file, because such a change would conflict with the split.
4. Change custom prompts that name `security-requirements.md` to use `$SECURITY_REQS`.

See the [guide page](guide/how/security-requirements.md) for the output of each action.

### orch-agent ask and backlog

Agents ask a question or record an out-of-scope finding with `orch-agent ask` and `orch-agent backlog`. The free text goes on stdin as one JSON object (ADR-0008); the bundled prompts use this form:

```sh
orch-agent ask --blocks $TICKET --answerer opus <<'EOF'
{"question": "One concrete question in one sentence",
 "context": "File/function and why it is unclear",
 "option": ["A=first possibility", "B=second possibility"],
 "suggest": "A"}
EOF

orch-agent backlog --from $TICKET <<'EOF'
{"title": "Short imperative title", "details": "What you noticed and where"}
EOF
```

- **Allowed keys:** `ask`: `question`, `context`, `option` (a list of strings), `suggest`. `backlog`: `title`, `details`. Any other key is an error.
- **Stay arguments:** `--blocks`, `--answerer` and `--db` for `ask`; `--from`, `--type` and `--db` for `backlog`.
- **When stdin is read:** only when stdin is not a terminal and `--question` (`ask`) or `--title` (`backlog`) is absent. Mixing stdin with free-text options ("not both") is an error.
- **Invalid input:** exits with code 2 and files nothing.
- **The argument form stays** (`--question "..." --option "A=..."`, `--title "..." --details "..."`) and is not deprecated.
- **Windows:** with an agent shell of cmd.exe or PowerShell, prefer stdin. Argument text passes through cmd.exe, which interprets metacharacters; stdin does not. The heredoc is a POSIX shell feature; in PowerShell pipe the JSON instead: `'{"title": "...", "details": "..."}' | orch-agent backlog --from $env:ORCH_TICKET`, and `'<json>' | orch-agent ask --blocks … --answerer …`. On PowerShell 5.1 write non-ASCII characters as `\uXXXX` escapes (or use PowerShell 7). With bash (Git Bash, MSYS2) the heredoc form works as on POSIX.
- **Migrating custom prompts** (copied with `orch prompts --copy` or hand-written; mainly Windows workspaces whose agents run under cmd.exe or PowerShell):
  1. find every `$ORCH ask` and `$ORCH backlog` line (and hard-coded `orch-agent ask`/`backlog` lines);
  2. move `--question`, `--context`, each `--option`, `--suggest`, `--title` and `--details` into one JSON object on stdin with a quoted `<<'EOF'` heredoc, and keep `--blocks`, `--answerer`, `--from`, `--type` and `--db` as arguments;
  3. or re-copy the bundled prompts with `orch prompts --copy` and merge your own edits.

  Prompts that are not migrated keep working.

### Decision records (ADR-0074)

A decision is a Beads issue of type `decision`, not a line in a file. orch creates and registers it; the prompt shows the ones that apply.

- **Writers.** An architect reports one decision in the result field `decision` (see [Result file](reference/result-file.md#decision)); orch creates and registers the record when the ticket merges. A human registers records with `orch decisions import` (from an existing decision log or ADR folder) or `orch decisions accept` (existing `decision` issues as they are now). An agent that creates or edits a `decision` issue with `bd` makes no decision: a new issue is not registered, and an edited registered record shows as `changed`.
- **Records and registry.** Before the ticket merges, orch creates the record (priority 4, no parent, no `role:` label, so it is never dispatched, with labels `decision` and `area:<name>` per area). After the merge succeeds it registers the record in the state map `decisions` (SHA-256 of title and description, date, ADR, areas, change, scope, `superseded_by`, `retired`, source) and closes it. Only a registered record whose stored text still matches its SHA-256 counts as a decision; `orch decisions list` shows the others as `changed` or `missing`.
- **Scopes.** A decision made in a change ticket has the scope `change:<name>`; the change merge moves it to `base`. A decision of a ticket outside a change has the scope `base` from its merge. A decision-only ticket (no file changes) merges as an empty commit and is reviewed like any other.
- **Supersession.** `supersedes` in the result names registered, unsuperseded records of the same repo. The registry marks them (`superseded_by`) and mirrors it as a `supersedes` dependency; a superseded record no longer reaches the prompt. A human can also supersede records with `orch decisions retire --by`.
- **Selection.** The prompt part "project decisions" lists, newest first, every base decision without an ADR, the base decisions with an ADR whose areas match the ticket's `area:<name>` labels, and the decisions of the ticket's change: one line each, within 6000 characters in total, with a final line `- (N more decisions left out; orch decisions list --repo <db>)` when the rest does not fit.

Commands (for humans; `orch-agent` has none):

| Command | What it does |
|---|---|
| `orch decisions import --repo <db> <path> [--dry-run] [--only <key>]...` | Reads a decision log (lines starting with `- `, optional date and `[ADR-nnnn]`) or an ADR folder (one entry per numbered Markdown file), creates, registers and closes one record per entry. Idempotent: an entry already registered (by key or ADR) prints `already registered`. `--dry-run` only lists the entries. `--only` limits the import to the given keys and exits 2 for a key not in the source. |
| `orch decisions list --repo <db>` | One line per registered record: id, date, ADR, scope, state (`ok`, `changed`, `missing`, `retired` or `superseded by <id>`) and title. |
| `orch decisions accept --repo <db> <id>...` | Registers existing issues of type `decision` that are not registered yet, as they are now, with scope `base` and source `accept`. All ids are checked before any is registered: an invalid, repeated or already registered id prints `decisions accept: <id>: invalid or already registered` and exits 2; an issue of another type prints `decisions accept: <id>: not a decision` and exits 2. Use it for a record a human wrote by hand, or to register records again after the registry in `.orchestra/state.json` was lost. It cannot take back an edit of a registered record: that record stays `changed` until its title and description are restored to the registered text. |
| `orch decisions retire --repo <db> <id>... [--by <id>] --reason <text>` | Takes registered records out of the prompt. Without `--by`, the records are retired; with `--by`, they are superseded by that record and linked with a `supersedes` dependency. It checks every id and `--by` before writing: each must be registered, not superseded or retired, not repeated, and `--by` must not be one of the ids. An empty reason is refused. A failure prints `decisions retire: <id>: <why>` and exits 2 without writing anything. The reason, with control characters removed and cut to 200 characters, is kept in the registry field `retired` and added as a Beads comment: `Retired (orch decisions retire): <reason>` or `Superseded by <id> (orch decisions retire): <reason>`. A failing comment or link prints a warning and exits 0. The record's status, labels and text stay as they are. A `missing` or `changed` record can be retired. There is no undo command yet; remove `retired` from the entry in `.orchestra/state.json` while orch is stopped. |

| Key | Status | Description |
|---|---|---|
| `[repos.<db>] decisions_file` | **removed** (ADR-0074) | No longer a known key and no longer read; `orch doctor` warns if it is still set. Import the file with `orch decisions import --repo <db> <path>` and delete the key. The placeholders `$DECISIONS` and `$SYS_DECISIONS` are removed with it. |

**Migration from a `decisions_file`.** Import the file when you upgrade: `decisions_file` is no longer read, so its decisions no longer reach prompts until they are records, and the key is reported as unknown. Run `orch decisions import --repo <db> <decisions_file> --dry-run`, then the import, then remove `decisions_file` from `orch.toml`. Older results without `decision` work as before. Rollback reverts the change merge: an older orch ignores the `decisions` map and the result field, and a repo that already removed `decisions_file` has to put the key and its file back to see its decisions again.

## 3. Plugins: new kinds and hooks

Besides kinds, strategies, doctor checks and hooks, a plugin can add change pipeline steps, see [Plugin step kinds](#plugin-step-kinds).

Keys a plugin reads are not in the key catalog (ADR-0086); like every key the catalog does not know, they are read from `orch.toml` only, as today, and a user, team or repo file that sets them fails or is ignored.

List plugins in `orch.toml`:

```toml
[plugins]
modules = ["mycompany.orch_ext"]     # importable modules
files   = ["orch-plugins/ci.py"]     # files relative to orch.toml
```

### A new kind

A kind is a processor for every role with `kind = "<name>"`:

```python
from beads_orch.adapters.beads.bd import bd_close
from beads_orch.platform.hooks import kind


@kind("echo")
def echo(db, issue, role, rc, state):
    """rc is the role's table from orch.toml; state is the dispatcher state (saved after you return)."""
    print(issue["title"])
    bd_close(db, issue["id"], "echoed")
```

A processor must leave the ticket in a state where it is not picked up again forever. Close it, set it back to `open` with a dependency or hold label, or call `beads_orch.app.kinds.common.needs_human`. For agent work, reuse the helpers in `beads_orch.app.gitops`, `beads_orch.app.agents` and `beads_orch.app.kinds.common` (`worktree`, `render`, `run_agent`, `fail`, `merge_or_hold`) instead of re-implementing them.

### Plugin strategies

A strategy is the CLI-specific part of an agent run. Register a `Strategy` subclass under the name that tools use in `agent = "<name>"`:

```python
from beads_orch.platform.hooks import strategy
from beads_orch.adapters.strategies import Strategy


@strategy("my-agent")
class MyAgent(Strategy):
    default_provider = "my-vendor"  # None: the tool's own name
    default_family = "qwen"  # None: unset; informational only

    def command(self, cmd, prompt, session, resume):
        """The argv: cmd with {prompt} replaced; add session flags only if the CLI has them."""
        return [c.replace("{prompt}", prompt) for c in cmd]

    def env(self):
        return {"MY_AGENT_NO_UPDATE_CHECK": "1"}

    def classify(self, stdout, stderr):
        """Return a strategies.Failure for a known quota or network message, else None."""
        return None

    def transcript(self, session, cwd, start, end):
        """The tool's own record of this run as a Path, if it can be named; never create or write it."""
        return None

    def usage(self, transcript, start, end):
        """Usage of this run read from `transcript`, or None."""
        return None
```

- `default_family` is the `family` of tools that do not set one; it is shown in the start line and `orch status` and decides nothing.
- The registry is `hooks.STRATEGIES`; a second registration under the same name replaces the first. Unknown names in `agent` are a load error.
- `env()` values are fixed by code: they are literals of the strategy, never taken from tickets, results or configuration.
- `classify` must only match anchored patterns of messages you have observed (for example the complete line `^You've hit your limit · resets 3pm \(UTC\)$`), never a loose substring such as `"limit"` or `"429"`. Return `None` when unsure; an unclassified run counts as an attempt as usual.
- `transcript(self, session: str | None, cwd: Path, start: datetime, end: datetime) -> Path | None` and `usage(self, transcript: Path, start: datetime, end: datetime) -> dict | None` are optional (ADR-0022); both default to `None`, so a strategy that defines neither records nothing. `session` is the session id when the strategy has `sessions`, else `None`; `cwd` is the run's working directory; `start` and `end` are aware UTC datetimes of the run. `transcript` only names a file: it must never create or write one. The path is recorded in the journal; orch never copies the file, and `orch logs` never opens it.
- `usage` returns a dict with `input`, `cached_input`, `cache_write` and `output` (ints ≥ 0), `models` (list of names) and `cost_usd` (a number ≥ 0 or `None`).
- **The transcript is untrusted input.** Bound the bytes and the line length you read, use only the fields you know, accept a count only when it is an `int` (not `bool`) ≥ 0 and a cost only when it is a finite number ≥ 0, and never use anything read from it as a command, an argument or a path to write to. Read records only through `strategies.read_jsonl(path, max_bytes=50 * 2**20, max_line=2**20)`: it yields nothing for a file over `max_bytes`, skips lines that are too long, do not parse or are not objects, and never raises `OSError`.
- orch calls both methods through one guard. A result of `transcript` that is not a `Path` to an existing file counts as `None`; a result of `usage` passes `journal.clean_usage`, which keeps only the six known keys with checked types and returns `None` when no token field is left. An exception from either method is logged as `<tid>: strategy <name> failed: <exception type>` and ignored, so a plugin cannot stop the loop or put arbitrary data into the journal.

**Probe attributes for `orch doctor` (ADR-0023).** A strategy opts in to the version and login probes of `orch doctor` by setting five optional class attributes. Without them its tools show `not probed`, because running an unknown program with `--version` could start a session or do anything else. No existing plugin strategy needs a change.

| Attribute | Default | Meaning |
|---|---|---|
| `probe_program` | `None` | the CLI the lists below are meant for; probes run only when the lower-cased stem of the tool's `cmd[0]` (`.exe`/`.cmd`/`.bat` stripped) equals it, so a wrapper such as `["wsl", "claude", …]` is not probed |
| `version_argv` | `None` | arguments appended to the tool's program for the version probe; `None`: no version probe |
| `login_argv` | `None` | arguments appended to the program for the login probe; exit code 0 means logged in; `None`: no login probe |
| `login_help_word` | `None` | probe login only when `<program> --help` lists this subcommand, else the line says `login status unknown` |
| `login_hint` | `None` | the hint of a failed login probe (default: `log in to <program>`) |

| Strategy | `probe_program` | `version_argv` | `login_argv` | `login_help_word` | `login_hint` |
|---|---|---|---|---|---|
| `generic` (and plugin strategies that set nothing) | `None` | `None` | `None` | `None` | `None` |
| `claude-code` | `"claude"` | `("--version",)` | `("auth", "status")` | `"auth"` | ``run `claude auth login` `` |
| `codex` | `"codex"` | `("--version",)` | `("login", "status")` | `None` | ``run `codex login` `` |

Probes run with a fixed argument list, a 10 s timeout, the user's environment plus `env()` and a temporary directory as working directory, and their output is data only. A probe must not start a session or change anything.

### Doctor checks

`orch doctor` runs a registry of checks. A plugin adds its own in the module or file listed under `[plugins]`; registration happens at import time:

```python
from beads_orch.app import doctor


def remote_access(ctx: doctor.Context) -> list[doctor.Result]:
    ...  # ctx.item is the repo db; read-only
    return [doctor.Result("ok", "origin reachable")]


doctor.register(doctor.Check("remote-access", "repo", remote_access, doc="remote answers"))
```

- `Check(name, scope, fn, needs_config=True, flag=None, doc="")`. `name` matches `^[a-z][a-z0-9-]{0,39}$`. `fn(ctx)` returns a list of `Result(status, message, hint="")`; `status` is `"ok"`, `"warn"` or `"fail"`, and the hint is shown for `warn` and `fail` only.
- `scope` is `"host"` (once), `"repo"` (once per repo, `ctx.item` is the repo's db name, in `orch.toml` order) or `"tool"` (once per tool a role references, `ctx.item` is the tool name). Lines of `repo` and `tool` checks are labelled `name:item`.
- `flag` is `None` (always runs), `"gate"` or `"live"`: the check runs only with `orch doctor --gate` or `--live`, and `ctx.deep`/`ctx.live` tell you which flags were given. `needs_config=True` skips the check when `orch.toml` does not load (`ctx.cfg` is `None`). `doc` is the one line `orch doctor --list` shows.
- `ctx` is a `doctor.Context` with `cfg`, `config_error`, `repos`, `tools`, `deep`, `live` and `item`.
- **Registration.** A duplicate name, an invalid name, scope or flag raises `ValueError` while the plugin loads; `orch doctor` reports it as a `fail` of the `config` check. The names of the built-in checks are reserved. Built-ins register first, so plugin checks run after them.
- **Containment.** A plugin check runs only in `orch doctor`, never in preflight (`orch run`) or the loop, so a plugin can still never stop the loop. An exception inside a check, or a return value that is not a list of `Result` with a valid status and string message and hint, becomes a `fail` line and the next check runs. Every message and hint has its non-printable characters replaced and is cut in length.
- **Read-only and bounded.** A plugin check must be read-only: it writes nothing to Beads, git or orch's state. It must also bound its own run time (pass a timeout to every subprocess or request). orch cannot interrupt a check that hangs, and a `BaseException` such as `SystemExit` is not contained (R-83 in [security/risk-register.md](security/risk-register.md), accepted).
- The built-in `prompts-dir` host check warns when a file in `prompts_dir` differs from its bundled prompt or cannot be read; it reports `ok` when copies match.
- **Older versions.** A plugin that calls `doctor.register` fails to import on a version without `beads_orch.app.doctor`. A plugin that must also run there guards the import:

  ```python
  try:
      from beads_orch.app import doctor
  except ImportError:  # older orch without `orch doctor`
      doctor = None

  if doctor is not None:
      doctor.register(doctor.Check("remote-access", "repo", remote_access))
  ```

### Hooks

```python
from beads_orch.platform.hooks import on


@on("merged")
def trigger_ci(db, ticket, branch): ...
```

| Event | Keyword arguments | When |
|---|---|---|
| `merged` | `db`, `ticket`, `branch` | after a merge into the ticket's base: the base branch, or the integration branch for a ticket of an integration change; after a change merge `ticket` is the epic (check `issue_type`) and `branch` the integration branch; not called for release merges (ADR-0140) |
| `ticket_done` | `db`, `ticket`, `role`, `result` | a work ticket passed its gate and was committed |
| `closed_unchanged` | `db`, `ticket`, `target` | a work ticket passed its attempt gate with a branch equal to its target and was closed without review or merge |
| `gate_flaky` | `db`, `ticket`, `command`, `output`, `tests` | a gate failed and passed on its `gate_rerun`; `output` is the first run's output tail; `tests` is the list of test ids named in the first run's output, possibly empty; a handler without `**kwargs` gets its TypeError logged |
| `provider_paused` | `provider`, `cls`, `until`, `detail`, `db`, `ticket` | a `quota` or `network` failure paused a provider; `cls` is `quota` or `network`, `until` the end of the pause, `db`/`ticket` the run that failed |
| `provider_resumed` | `provider`, `cls` | a pause ended by expiry (not by `orch unpause`); `cls` is `quota`, `network` or `manual` |
| `answered` | `question`, `by` | a question was answered (human or agent); `question` is a dict of the stored question file, and the payload is unchanged by the typed records (ADR-0136); it can carry `asked_for` (the `--answerer` the agent gave), `triage_role` (the answer role a human question was triaged to) and `reused_from` (the earlier question a repeat took its answer from, with `by` = `orch`), and `stop` (`attempts` or `review-rounds`) on a limit stop triaged before `needs-human` (ADR-0048) |
| `needs_human` | `db`, `tid`, `why` | a ticket got `needs-human`; every hold (limit stops, an environment merge block, a held pipeline) emits it together with its label and notification. A failed review-request sync (ADR-0090 Decision 7) is not a hold: it notifies only and emits no `needs_human`. |
| `delegated` | `db`, `ticket`, `target`, `epic` | a work package became an epic in a repo; the payload is unchanged by the typed records (ADR-0136) |
| `notify` | `text`, `title` | the built-in channel hook `hook`: it replaces ntfy as the default channel when at least one hook is registered, and runs when `hook` is named in `channels` |

**Pauses, `orch pause` and `orch unpause`.** `orch pause <provider> [--for DURATION | --until TIME] [--reason TEXT]` records an open-ended or time-limited manual pause for one configured provider. `orch pause --all` records a workspace dispatch pause that prevents new tickets and agent runs from starting; merges continue. The top-level `dispatch_pause` state field stores `by`, `since`, `until` (which may be null) and `reason`. Provider pause entries store class `manual` with `by`, `since`, and `until = null` for an open-ended pause. `orch unpause [<provider>]` removes the pause of one provider; without a provider it removes every provider pause and the dispatch pause. It prints `unpaused <provider>` or `dispatch resumed` (or `nothing paused`). Manual pauses do not end automatically when `until` is null. Two limits apply to quota pauses: the reset time is capped at 8 days, and on Windows without the `tzdata` package `ZoneInfo` fails for every zone, so every quota pause is one hour. That is safe and keeps the package stdlib-only (ADR-0004); install `tzdata` yourself if you want exact reset times there. `orch pause --all` and the profile holds of [office hours](#office-hours-machine-local-machinetoml-adr-0045) combine: a kind of work is held when either holds it, so a pause holds tickets in off hours and a profile can hold merges while no pause is set. `orch drain [--reason TEXT]` and `orch undrain` are the other way to stop new work: they store the top-level `drain` state field (`by`, `since`, `reason`), and while it is set the admission manager starts no new unit but lets started work finish, reviews and merges included; the field is absent when no drain is set and older versions ignore it.

Hooks run in the dispatcher process with the operator's rights. An exception in a hook is logged and ignored, so the loop keeps going.

**Subscribers and their order (ADR-0129).** The bus delivers each event to these subscribers in this order: `plugin-hooks` (`merged`, `closed_unchanged`), `release-trigger`, `notifications`, `journal`, `follow-up`, `flag-propagation` (on `UnitCreated` and `ChangePlanned`: it records a request in the `carries` section of `state.json`, and the pass carries priority, the expedite mark and the release flag to the created unit, ADR-0145). The merge notification therefore follows the `merged` hook. A plugin that wants these reactions keeps using the `notify` hook (the channel for every notification the `notifications` subscriber sends) and the `merged` hook; there is no new hook, event or journal line type.

**Delivery through the outbox (ADR-0122).** `merged` and `closed_unchanged` are not called inline: orch stores the event in the `outbox` section of `state.json` and then delivers it to the hooks. Each hook runs at most once per event, also across a restart: orch records the delivery before it calls the hook, so a crash between the two loses that call and never repeats it. A hook that was still pending when orch stopped runs at the next start, after the plugins are loaded. A hook registered after an event was published does not get it. The keyword arguments of both hooks are unchanged, and the other hook events are still called directly. Log lines:

- `events: <subscriber> failed on <key>: <error>` (the subscriber is `plugin-hooks`; the delivery is not retried)
- `events: outbox not written (<error>); delivering <key> in memory` (the hook still runs once, as before)
- `events: delivering <n> pending events` (at start)
- `events: skipped stored entry <key>: <why>` (a stored entry that cannot be read is never delivered)

**Event versions.** The version in an event's key is, for a ticket event, the version its transition saved in the ticket record, so the versions of one ticket can skip numbers. Change and run events keep the outbox numbering (one more than the highest stored version of the unit).

### Plugin notification channels

A channel delivers one notification. Register it with `hooks.channel`, then name it in `[notify] channels` or in the `channels` of an event:

```python
from beads_orch.platform import hooks, secrets
from beads_orch.platform.config import C


@hooks.channel("chat")
def chat(n) -> bool:
    token = secrets.resolve({"secret": "chat-token"}, None, C.keyring_service)
    ...  # post n.title and n.text
    return True
```

- The function takes one `notify.Notification` (frozen dataclass: `event`, `group`, `priority` 1..5, `title`, `text`, `db`, `subject`) and returns `True` only when it sent. A return of anything else counts as not sent, and when no channel sent, orch logs the notification to the console.
- A channel must not raise; orch catches an exception anyway, logs `notify: channel <name> failed: <type>` and goes on.
- It escapes markup itself: `title` and `text` are cleaned plain text, not escaped for your target format.
- It reads its secrets with `secrets.resolve`, never from `os.environ` directly. The example above looks up the secret `chat-token`: `orch secret set chat-token` stores it in the keyring, and `ORCH_SECRET_CHAT_TOKEN` supplies it through the environment. `[notify]` accepts a secret reference table only for `ntfy_url` and `ntfy_token`, so a plugin does not put one under its own `[notify]` key.
- `ntfy` and `hook` are built in and cannot be replaced; a second plugin channel of the same name replaces the first. Names match `[a-z][a-z0-9-]{0,39}`.
- To send an event from a plugin, call `notify.event(name, text, db=..., subject=..., title=...)` with a name of the [catalogue](#notifications); an unknown name is sent as `message`. It never raises.

### Gate backends (ADR-0079)

A gate backend is plugin code that runs a stage's gate in place of the built-in `shell` backend, which is today's gate (the gate shell, `gate_setup`, `ORCH_GATE_STATUS`, `classify_gate`) and the default of every stage. orch keeps the controller parts: the choice of the command (gate command, `gate_rules`), reuse, admission, the timeout, rerun, flaky counting, the journal line and the send-back. A backend only says how a gate is executed and what came out. Register it with `hooks.gate_backend(name)`; the name matches `[a-z][a-z0-9-]{0,39}`, `shell` is reserved, and a second registration of a name replaces the first with a log line. orch makes one instance per gate run and passes the backend's options table.

Two kinds, set by `kind` (subclass `LocalBackend` or `RemoteBackend` from `beads_orch.adapters.gatebackends`). Both implement `available() -> str | None` (`None` when it can run, else a short reason for `orch doctor`) and `fingerprint(request) -> str` (a digest of what the backend runs, for [gate reuse](architecture.md#gate-reuse); it should only read files, and a raising `fingerprint` turns reuse off for that gate and never fails it).

- **Local:** `argv(request) -> list[str]` returns the argument list; orch starts the process itself, in the worktree, with admission, the process group, `nice`, the timeout and the resource readings. `parse(request, rc, output) -> dict` turns the exit code and output into a result. The backend never starts a process.
- **Remote:** `submit(request) -> str` returns a handle for the request's `commit`; `poll(handle) -> dict | None` returns `None` while queued or running.

A backend may set `definition`, a tuple of globs of the files that define what it runs (see below).

**Adapter names.** A built-in backend in `adapters/gatebackends.py` uses only these public names of `adapters/gate.py`: `as_text`, `files_collection_failure`, `gate_hang`, `gate_hung_seen`, `gate_profile`, `gate_readings`, `gate_script`, `gate_started`, `gate_tree`, `GateRun`, `hang_dict`, `head`, `remove_status`, `run_root`, `safe`, `status_word`, `take_hang`, `take_profile`, `take_readings` and `take_started`. They are the adapter's contract (ADR-0163 Decision 3): a rename changes `adapters/gatebackends.py` in the same change. Names with a leading underscore are private. A plugin backend should not import `adapters.gate`; it uses the `Request`, `Result` and `LocalBackend`/`RemoteBackend` API described here.

#### Request and result

`Request` (frozen dataclass): `repo`, `worktree`, `tree`, `commit`, `stage` (`attempt`, `integration`, `base`, `release`), `selector` (the command orch selected, `gate_rules` included, unchanged), `check` (the attempt check, `""` elsewhere), `setup` (`gate_setup`), `changed` (paths, or `None` for everything), `report_dir`, `env` (the [gate variables](#gate-variables-and-files)), `timeout_s`, `rerun_tests`, `resources` (`gate_workers`, `nice`, `cpus`), `run_dir` and `options`.

What `parse` or `poll` returns is untrusted data (REQ-385): `read_result` reads only these keys, drops the rest and logs a dropped value by name, never by content. Anything that is not a dict is `env`.

| Key | Bound | Otherwise |
|---|---|---|
| `status` | `pass`, `fail`, `env`, `timeout` or `unavailable` | `env` |
| `steps` | at most 50 of `{name, status, duration_s, cache_hit}`; name `[A-Za-z0-9_.:/ -]{1,80}`; status `pass`, `fail`, `skip`, `env` or `timeout`; `duration_s` finite, `0..10^6`; `cache_hit` a bool | the step or value is dropped |
| `junit` | at most 16 paths, each a regular file inside `report_dir` | the path is dropped |
| `failed_tests` | at most 10 ids in the form orch already accepts, none starting with `-` | the id is dropped |
| `output` | the last 64 KiB | cut |
| `extra_fingerprint` | `[A-Za-z0-9._:-]{0,128}` | dropped |

Step names and test ids are display only; they never become arguments or code.

#### Choosing backends per stage

```toml
[repos.app.gate_backends]
attempt = "shell"
base = ["shell", "dagger"]
release = "dagger"

[repos.app.gate_backend_options.dagger]
definition = ["dagger.json", ".dagger/**"]
rerun = true
```

The stages are `attempt`, `integration` (a merge into a change's integration branch), `base` (the full merge gate) and `release`; a missing stage is `["shell"]`. A value is a name or a non-empty list of distinct names. `config.load` rejects an unknown stage, an empty list, a duplicate, a malformed name and options of the wrong type; a name no plugin registered is not a load error but a `fail` of the `gate-backends` doctor check and an `env` result at the gate. The backends of a stage run one after the other in the listed order, the stage passes only when every one passed, and the first result that is not `pass` ends it. Each run is one journal line.

With no table, every stage uses `shell` and nothing changes: command, environment, finding text, journal line and fingerprint are those of a workspace without backends.

#### What orch keeps

- **Reuse:** a stage that is exactly `["shell"]` keeps its fingerprint. Otherwise the fingerprint adds each backend's name and `fingerprint(request)`; a passing result's `extra_fingerprint` is stored and compared at reuse. A `gate_ok` record of a remote stage is reused only for the same commit.
- **Admission:** a local backend takes the stage's admission slot like any gate; a remote backend holds none while it waits.
- **Rerun and flaky:** `shell` keeps `gate_rerun`. A non-shell backend is rerun once when its options set `rerun = true`, the first result is `fail` and the command was not chosen by `gate_rules`; the rerun request carries `rerun_tests` (the first result's `failed_tests`; empty means the whole selector). A pass on the rerun is a flaky pass, named with the backend.
- **Journal:** a stage that is not `["shell"]` writes `backend` and `steps` on its gate lines, and `fallback_of` on a line of the `local` fallback. Lines of `shell`-only stages are unchanged; a missing `backend` means `shell`.
- **Send-back:** for a non-shell backend the finding reads `Acceptance gate failed (<backend>: <selector>), step <step>. Failing tests: <ids>. Reproduce with: orch gate run <ticket> --stage <stage> --backend <backend>.` followed by the output tail; `<step>` is the first failed step or `unknown`.

A backend that raises, is not registered or is not `available()` at gate time gives `env` and never passes or stops the loop.

#### Remote backends

orch never pushes and gives a remote backend only the worktree's commit id; a worktree with uncommitted changes is `unavailable`. A result counts only when `poll` returns it for the handle of that submit. Options in `[repos.<db>.gate_backend_options.<name>]`:

| Option | Default | Meaning |
|---|---|---|
| `poll_s` | 30 (5..3600) | seconds between `poll` calls |
| `queue_timeout_s` | 3600 | how long `poll` may return `None` |
| `max_runs_per_day` | 20 | submits per repo and backend per UTC day |
| `fallback` | `ask` | `wait`, `local` or `ask` |

When `submit` or `poll` raises, the queue timeout passes, the cap is reached or the result is `unavailable`, the fallback applies: `wait` keeps polling until `timeout_s` and then counts `timeout`; `local` runs the stage with `shell` instead and journals `fallback_of`; `ask` ends the gate as `env`, which routes the ticket to needs-human without counting an attempt. A fallback never counts as a pass. A backend that pushes a commit somewhere needs its own ADR first (`beads-orch-7aym`).

#### Gate definitions and approval

The files that define what a backend runs live in the repo, so an agent can change them on its branch. The definition globs are the union of each used backend's `definition` and the `definition` option of every backend a repo uses in any stage, `shell` included (for a `Makefile` or `Taskfile.yml` behind `test_command`):

```toml
[repos.app.gate_backend_options.shell]
definition = ["Makefile", "ci/**"]
```

In a repo with `require_approval = "policy"`, a change to a matching path adds the [approval rule](#merge-approval-reposdb-require_approval-reposdbapproval) `gate-definition:<glob>` (it counts for the factor `contract-files`), so a human approves the merge. `orch doctor` warns (check `gate-backends`) when a repo with `require_approval = false` has definition globs. The check also lists each configured backend as `ok`, or `fail` when it is not registered or not available.

#### Replaying a gate: `orch gate run`

`orch gate run <ticket|branch> --stage <attempt|integration|base|release> [--backend <name>]...` runs the gate orch would run, in the ticket's worktree or a temporary detached worktree of the branch (removed afterwards), and prints `<backend>: <status> in <s> s` per backend and a line per failed step; with two or more `--backend`, a last line `backends agree` or `backends differ`. A remote backend runs only when named. It writes no state, journal line, Beads change or ref and takes no instance lock or admission slot (a remote run counts against `max_runs_per_day`). Exit code 0 when every run passed, 1 when one failed, 2 for `env`, `timeout` or `unavailable`.

#### A plugin backend

A backend is plugin code with the trust of `[plugins]`: it runs with the dispatcher's rights, and the `loaded-file` approval rule covers changes to its file.

```python
import sys

from beads_orch.adapters.gatebackends import LocalBackend
from beads_orch.platform.hooks import gate_backend


@gate_backend("fake-local")
class FakeLocal(LocalBackend):
    def available(self):
        return None

    def fingerprint(self, request):
        return self.options.get("fp", "")

    def argv(self, request):
        return [sys.executable, "-c", "import json; print(json.dumps({'status': 'pass'}))"]

    def parse(self, request, rc, output):
        return {"status": "pass" if rc == 0 else "fail", "output": output}
```

Select it with `[repos.app.gate_backends] base = ["shell", "fake-local"]` and list the file under `[plugins] files`.

Migration: none. Without the tables every gate runs as before. To opt in, add `[repos.<db>.gate_backends]`; rollback: remove the tables (stored `gate_ok` records of non-shell stages no longer match, so those gates run again).

### Plugin features

A plugin can register a feature for an opt-in `orch.toml` setting that leaves a function of orch off when it is absent. `Feature` has `name` (lowercase name), `since` (version), `keys` (zero to eight dotted `orch.toml` paths for a `default_on` feature, one to eight otherwise), `docs` (documentation pointer), and `summary` (what the feature does). Optional `default_on` (`bool`, default `False`: the feature works without any key being set), `tunes` (zero to 16 catalog paths of settings that tune the feature), `commands` (zero to eight top-level command names that belong to it) and `prompts` (zero to eight bundled prompt names it uses) describe what the feature covers; the mechanism guide check (`tests/unit/test_mechanism_guide.py`) reads them for the built-in features. A plugin's `docs` stays free text. `register_feature(feature, *, module=None)` takes an optional `module`, the name of the module that registers the feature. Optional `applies(Config) -> bool`, `configured(Config) -> bool` and `check(Config) -> list[str]` callbacks select where it applies, how it is enabled and which inconsistent settings to report. Registration rejects duplicate names and malformed descriptors with `ValueError`.

Use one of three patterns: rely on the default `configured` check, which considers the feature set up when any declared key exists; provide `applies` when the feature is relevant only to some configurations; or provide `configured` and `check` when setup or consistency needs custom logic. `check` runs only after the feature is applicable and configured.

```python
from beads_orch.platform import hooks


hooks.register_feature(
    hooks.Feature(
        name="remote-cache",
        since="1.2.0",
        keys=("tools.cache",),
        docs='"Remote cache" in the plugin guide',
        summary="remote cache support",
    )
)
```

When a change adds an opt-in `orch.toml` setting without which an orch function stays off, register a `Feature` in the module that implements it. This also applies to plugin features. There is no automatic guard.

Migration: none.

### Creating a ticket from a plugin or kind

Create tickets that orch makes on its own through `beads.ensure_ticket(db, key, title, desc, lbls, ..., closed_ok=...)` (or `create_child(..., key=...)`), not `bd_create`, so a retry after a crash reuses the ticket. Give the key one logical operation (a test fails on `bd_create` or an unkeyed `create_child` in orch's own modules), add whatever tells episodes apart (a run id, an index, a round, `key_part(text)` for free text), and pass `closed_ok=False` when a later episode with the same key must get a new ticket. The marker is the last description line, `orch-key: <key>`. See "Creating tickets once" in the architecture page.

## 4. Changing orch itself — with orch

beads-orch is developed with its own workflow. Add it to your workspace like any project repo; run `orch init --workspace` in the system repo and the generated skeleton's `orch.toml` contains a commented `[repos.beads-orch]` block. For a single-repo setup, run `orch init` inside the beads-orch checkout to get a single-repo config. Then:

1. `bd init` in your beads-orch checkout (on `develop`).
2. `orch plan --repo beads-orch "Add a hook for …"`. The repo architect reads [AGENTS.md](../AGENTS.md), [docs/agents/](https://github.com/tommylehmann/beads-orch/tree/develop/docs/agents) and this file, and cuts tickets.
3. Agents work in worktrees; the gate is `ruff check . && ruff format --check . && pytest`. The tests run the whole flow with fake `bd` and fake agents, so a change that breaks the dispatcher fails its own gate.
4. After `orch approve`, release a new tag and update the installed dispatcher (`pipx install --force …@vX.Y.Z`), by hand or with the [release pipeline](#release-pipeline-reposdbrelease) (`release`, `command:install`, `restart-self`).

**Keep the running dispatcher separate from the checkout it works on.** It must be installed from a tag, not editable. Otherwise a merge would replace the code of the dispatcher while it runs.

### The Tracker and Vcs ports (ADR-0125)

Code inside orch reaches Beads and git through two ports in `src/beads_orch/ports/` ([Target architecture](architecture-target.md), ADR-0119). They are `typing.Protocol` classes marked `runtime_checkable`, so any object with the right methods satisfies them:

- **`Tracker`** (`ports/tracker.py`) covers one Beads database. The adapter is `adapters.beads.BeadsTracker`, obtained with `tracker(db)`. Every method makes one call to a named function in `adapters/beads/bd.py`, so the pass cache, the call counting and the per-database lock apply to it. No module other than `adapters/beads/bd.py` calls `bd`.
- **`Vcs`** (`ports/vcs.py`) covers one repo. The adapter is `adapters.git.GitVcs`, obtained with `vcs(db)`. It contains the single branch mover of ADR-0019: `merge_into(source, target, *, allowed, trailers=()) -> MergeOutcome` and `move_branch(target, new, old, *, allowed, message="") -> MoveOutcome`. The `allowed` predicate is required and stays policy in `gitops` (`movable`, `release_movable`). A target it rejects gets kind `refused` before anything is read or written. `adapters/git.py` is the only module that passes `update-ref` or `commit-tree` to git.

`tests/unit/test_port_boundaries.py` checks both rules in the gate.

**Fakes for tests.** `tests/fakes/tracker.py` has `MemoryTracker`, an in-memory issue database with no process or filesystem access. `tests/fakes/vcs.py` has `MemoryVcs`, with commits, refs and checkouts in memory under a given root. Use them in unit tests instead of patching `bd.bd` or `ops.git` one attribute at a time. The fake `bd` binary in `tests/fakes/bd` stays: `BeadsTracker` runs against it.

**Contract suites.** `tests/integration/test_contract_tracker.py` runs each case against `BeadsTracker` over the fake `bd` and against `MemoryTracker`. `tests/integration/test_contract_vcs.py` runs each case against `GitVcs` over a temporary git repo and against `MemoryVcs`. Each suite also checks that both implementations are instances of the Protocol and that each public method has the Protocol's signature. A new adapter or fake for either port is added as one more parameter of its suite and must pass every case. A change to a port changes its Protocol, both implementations and the suite together.

**The `GateRunner` port (ADR-0163).** The gate of a merge is the `GateRunner` port (`ports/gate_runner.py`): a `GateRequest` (unit, scope, command, checkout) goes in and a `GateOutcome` (passed, seconds, failure `env` or `code`, and the message `why`) comes out. The production adapter is `app.gate.TicketGate`, which runs the whole gate with reuse, state and the journal; `app/merge.py` builds it. `adapters/gate.py` holds the files and processes that the gate calls, and it is not a `GateRunner` itself. The test fake is `ScriptedGate` in `tests/fakes/gate.py`, which returns the outcome that a case sets and starts no process. `tests/integration/test_contract_gate.py` runs each case against both.
