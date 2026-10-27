# Design

## Context

Code facts the decisions rely on:

- **Where ids are chosen.** Agents pick sequential ids from the files of their own branch:
  - `architect.md` says the ADR follows "the existing numbering" and `system-architect.md` says "next free number";
  - the security-architect prompts write `REQ-*`, `SREQ-*`, risk ids (`R-`) and STRIDE rows;
  - in this repo, proposals name the expected numbers ("REQ-285 … unless a change merged in between takes them") and the change's first task writes the ADR, the index lines and the threat-model rows on the integration branch.

  No source sees other branches, so two branches pick the same number.
- **Paths.** Each repo configures `adr_dir`, `security_dir` and `decisions_file` (`agents.render` passes them as `$ADR_DIR`, `$SECURITY_DIR` and `$DECISIONS`). In this repo, the 66 local branches hold ids only in those paths, except for example ids in archived OpenSpec specs (`REQ-999`).
- **Branches.** Ticket branches, `feature/<change>` integration branches (ADR-0019), `docs/` proposal branches, `chore/release-*` branches and the base are all local heads of the repo (`refs/heads/*`). orch never pushes, so every open branch orch knows is local.
- **orch-agent.** `agentcli.main` serves `ask`, `backlog` and `result` and knows its run from `ORCH_AGENT_CONFIG`, `ORCH_DB` and `ORCH_TICKET`. `ask` already writes orch's local state under the state lock (`set_notify_deferred`, `q_save`). The agent-confinement spec lists the subcommands.
- **State.** `state.json` sections named in `_DICT_SECTIONS` are merged per entry by `save_state`, so an entry another process adds survives a save of the dispatcher's copy. `state_lock()` holds `state.lock` (10 s timeout, a lock older than 30 s is stolen), so nothing slow may run inside it.
- **Index guard.** `tests/unit/test_req_index.py` checks that every `test_req<n>` resolves to a row or index line. It does not need consecutive ids. ADR-0044 forbids reusing or renumbering an id.

Goals:
- two branches never get the same new id from the command;
- the agents that write ids use the command;
- the planned ids of a proposal stay reserved until the change writes them.

Non-goals:
- keep-both conflicts at the end of a table or file;
- renumbering existing collisions;
- enforcing the command;
- several orch processes on one workspace.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The four ADDED requirements of `id-allocation` get ids in spec order and class `spec` in the threat model's Requirement index. At the time of writing, the next free ids on every local branch are REQ-288 to REQ-291 (after REQ-287 of ADR-0050). The ADR assigns them, unless a change merged in between takes them. The MODIFIED agent-confinement requirement has no REQ id and gets none.

| ID | Requirement | Capability |
|---|---|---|
| REQ-288 | Ids are reserved across every local branch | id-allocation |
| REQ-289 | A reservation holds until the base branch passes it | id-allocation |
| REQ-290 | A reservation request is checked before anything is read | id-allocation |
| REQ-291 | Prompts reserve ids before they write them | id-allocation |

## Decisions

### 1. The agent reserves ids with a command when it needs them

`orch-agent ids <prefix> [--count <n>]` (in agent runs; owner `ORCH_TICKET`, repo `ORCH_DB`) and `orch ids <prefix> [--count <n>] [--repo <db>]` (for humans; owner `human`; `--repo` needed when the workspace has more than one repo) print `n` new ids, one per line, and exit 0. Both share `cli.cmd_ids`, as `ask` and `backlog` share theirs.

Rejected:
- **orch reserves ids itself at plan time or dispatch.** orch cannot know which families, or how many ids, a ticket or proposal will need. A fixed block per ticket leaves gaps for every ticket that writes none.
- **A prompt placeholder with the highest ids in use.** Two runs started at the same time read the same numbers. This is the collision the change removes.
- **A counter in Beads.** Every reservation would be a `bd` write (about 4 s each after the export change of 2026-10-25), and concurrent `bd` writes from agents are the open risk named in `beads-orch-dxl`.

### 2. The scan covers every local branch, in the configured paths only

The paths are the repo's non-empty `adr_dir`, `security_dir` and `decisions_file`. With none of them configured, the command fails (Decision 4).

One `git grep -o -w -E -e '<prefix>[0-9]+' <every refs/heads/*> -- <paths>` call (argument list, run in the repo) gives `ref:id` lines. Only numbers of 1–6 digits count. For `ADR-`, one `git grep -l -e '' <refs> -- <adr_dir>` call adds the leading digits of each file name, so ADRs titled without `ADR-NNNN` also count. A ref that `git grep` cannot read gives the `env` error of Decision 4, never "no id".

The scan runs outside the state lock. A new id written in the meantime came either from a reservation, which is checked under the lock, or from outside the command, which is out of scope.

Rejected:
- **The base branch only.** It misses the observed case: both ids were on open branches.
- **Only `feature/*` and integration branches.** Ticket branches on the base, `docs/` proposal branches and release branches also add ids.
- **The whole tree.** Example ids (`REQ-999` in an archived spec) and code constants would raise the numbers.
- **The run's uncommitted worktree.** A retry finds its own ids in its reservations and on its branch. Reading another run's worktree would cross confinement.

### 3. Reservations live in `state.json` until the base branch passes them

- **Choosing and recording.** Under `state_lock()`, the command reads the `ids` section from disk. The next number is one more than the highest of:
  - the scan result;
  - every live reservation of the same repo and prefix.

  It records `ids["<db>:<prefix><n>"] = {"ticket": <tid or "human">, "at": <ISO time>}` for each printed id and writes the file, all in one hold.
- **Section merge.** `ids` joins `_DICT_SECTIONS`, so the dispatcher's next save keeps the new entries.
- **Pruning.** In the same hold, the command drops the reservations of that repo and prefix whose number is at most the highest number of the prefix on the base branch (`base_of(db)`).
- **Malformed entries.** A key that does not parse as `<db>:<prefix><n>` is ignored when choosing and is left in place. A value that is not an object counts as a reservation, so a damaged file never lowers a number.

A proposal's planned ids live only in `openspec/changes/<name>/` text, which the scan does not read. The reservation therefore has to outlive the proposal ticket until the change writes the ids into the configured paths and merges into the base. That is why pruning keys on the base and not on the ticket.

Rejected:
- **Release a reservation when its ticket closes.** That loses a proposal's ids before the change writes them.
- **A separate file with its own lock.** That is a second lock protocol, while `state.json` already has per-entry merge and the lock.
- **A time limit on reservations.** A change can stay open for days. An unused reservation costs only a gap.

### 4. Input checks and errors

- `<prefix>` must match `[A-Z]{1,8}-?`. `--count` must be an integer from 1 to 20. Anything else exits 2 with `orch-agent ids: <reason>` before git or the state is touched.
- For `orch ids`, an unknown `--repo` is rejected the same way, and so is a missing `--repo` in a workspace with more than one repo.
- `orch-agent ids` outside a run exits 2 with the existing `OUTSIDE_RUN` text.
- A repo without `adr_dir`, `security_dir` and `decisions_file` exits 2 with `repo <db> configures no adr_dir, security_dir or decisions_file`.
- A failed `git grep` (other than "no match") or `for-each-ref` exits 1 with `ids: cannot read the branches of <db>: <cleaned one-line stderr>`.
- A lock timeout exits 1 with the `TimeoutError` text.
- On every error, nothing is reserved.

### 5. Output format

Each line is `<prefix><n>`. If the highest number found (scan or reservation) was written with leading zeros (`0050`), `n` is zero-padded to that width. Otherwise `n` is unpadded. With nothing found, numbering starts at 1, except `ADR-`, which starts at `0001` (the `NNNN` of the architect prompt). Nothing else is printed on stdout. The `orch ids` help and `docs/extending.md` show `ADR-`, `REQ-` and `R-` as examples.

Rejected:
- **A configured width per prefix.** That needs a new `orch.toml` key for a rule the files already show.

### 6. The prompts reserve, the planner copies

The rule goes into these bundled prompts, as one paragraph next to the existing `$ORCH` instructions:
- `proposer.md`, `architect.md`, `security-architect.md`, `system-architect.md`, `system-security-architect.md`, `worker.md`: a new ADR number, `REQ-`/`SREQ-`, risk, DFD or STRIDE row id in `$ADR_DIR`, `$SECURITY_DIR` or `$DECISIONS` comes from `$ORCH ids <prefix> --count <n>`, and the agent writes exactly the printed ids. Ids the ticket or change already names stay as they are.
- `merge-resolver.md`: when both sides use the same id, reserve new ids for the side being merged in and renumber only that side.
- `openspec-input.md`: the ids a change names are reserved; copy them into the tickets verbatim and never choose new ones.

First lines and the spec-input headings stay unchanged, so the fake agent and `test_req25_b_*` still recognise every role. `tests/fakes/` does not change. The planner itself writes no ids into the configured paths, so `planner.md` is unchanged. The tester and reviewer prompts do not number anything.

Rejected:
- **Leave the rule to each workspace's own prompts.** Every workspace with parallel dispatch has the problem.
- **Have the reviewer reject ids that were not reserved.** That is enforcement, a non-goal. Reviews stay about the diff.

### 7. State and compatibility

- `ids` is a new top-level dict section of `state.json`. A file without it loads as `{}`. An older orch reading a newer file treats `ids` as an unknown top-level key, keeps it, and merges it as a scalar.
- No `orch.toml` key, result-file field, journal field, hook event, kind, label, placeholder, module or dependency is added.
- The new `orch-agent` subcommand widens the agent-confinement requirement (MODIFIED). The `orch` subcommand gets help and completion through the existing parser rules (cli-help).

## Invariants

- **No push, tags only created, branch moves only through `merge_into`:** untouched. The command runs only `git for-each-ref` and `git grep` and creates or moves no ref.
- **No `shell=True`:** git runs with argument lists. The prefix reaches git only after the check of Decision 4, as a `-e` pattern.
- **Agent output is untrusted:** the prefix and count are checked, and branch content yields only bounded integers. No text from a branch is printed, logged or passed on.
- **Hooks never stop the loop:** untouched. No event is added.
- **State lock:** held only for the read, choose and write of the `ids` section, never during the scan.

## Risks / Trade-offs

- **Gaps.** A reserved id that is never used stays a gap, as do ids a malicious or confused agent reserves in bulk (at most 20 per call). The guard allows gaps. ADR-0044 forbids reuse, not gaps.
- **Inflation by branch content.** An agent can write `REQ-999999` on its branch to raise the next number for everyone. Numbers of seven or more digits are ignored. Within that bound, the cost is gaps only.
- **Ids written without the command.** A human or an older custom prompt still collides as today. The scan of every branch makes their ids visible to the next reservation.
- **Keep-both conflicts remain.** Two changes appending index lines or decision lines at the same place still conflict, but distinct ids make the resolution mechanical. Whether that is cheaper than today is measured in the Workflow follow-up.
- **Old open proposals.** A proposal written before this change names ids it did not reserve. The scan does not read `openspec/changes`, so another branch can take them before the change writes them. The first task of such a change re-reserves (tasks note this).

## Security

- **New flow:** `orch-agent ids` → `state.json` (`ids` section). The input is the agent's prefix and count after the checks of Decision 4. The output is ids built from orch's own arithmetic. This is the same crossing as `orch-agent ask` writing the question file and the state. A forged entry in `ids` can only raise numbers (gaps), the R-35/R-120 class, rated L1 × I1, Accepted (band).
- **New read:** branch content of every local head, in the configured paths. Only `\d{1,6}` after a checked prefix is used. Nothing is echoed, and the error text is git's stderr through `one_line(clean(...))`.
- **No secret, network or Beads write is involved.** The assessment entry in the threat model records this (task 1.1). No new `security` REQ is expected unless the assessment finds a crossing this section misses.
