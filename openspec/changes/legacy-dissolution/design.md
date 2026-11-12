# Design

## Context

- **Where phase 2 stands:** see proposal.md, "Why". The decision record is ADR-0168. Its Decision 3 table sets the target of each module and lets a step refine a row when the code shows a better cut.
- **The layer rules** are in `tests/unit/test_import_boundaries.py` (`LAYERS`). `store` and `adapters` may import `core`, `ports`, `platform`, their own layer, and `legacy` for as long as it exists. They may not import each other or `app`. `platform` may not import `store`, `adapters` or `app`.
- **What blocks a move:** a module can only move when every importer is still allowed to import it afterwards. The import map of develop 31d20066 (computed with the classifier of Decision 2) shows the blocking edges:

| Edge (importer → moved module) | Names | Blocks |
|---|---|---|
| `state` (to store) → `beads`, `shared` (to adapters) | `bd_create`, `ensure_ticket`, `issue`, `label_value`, `shared.write`, `memories` | P2-6 |
| `decisions` registry (to store) → `beads` | `bd_create`, `bd_close`, `comment_add`, `dep_add`, … | P2-6 |
| `adapters.gatebackends` → `state` | `take_remote_run` | P2-6 |
| `adapters.reviewreq` → `state`, `gitops` | `OID_RE`, `approval_of`, `approval_tip` (in `_read_approval`) | P2-6, P2-7 |
| `adapters.specs` → `gitops` | `needs_human` (in `_hold_epic_once`), `_ID_OK` | P2-7 |
| `adapters.gate`, `adapters.gatebackends` → `pool`, `progress` | `admit`, `gate_expedited`, `pool_need`, `estimate`, `phase` | P2-9 |
| `adapters.notify`, `adapters.reviewreq` → `approval` | `clean`, `decision_text` | P2-9 |
| `pool` → `state`, `gitops` (lazy) | `load_state` in `gate_expedited`, `ticket_base` in `gate_waits_with_targets` | P2-9 |
| `pool` → `app.admission` | `Admission`, `admit` (found by `scripts/layer_cut.py`) | P2-9 |
| `agentcli` → `cli` | `cmd_ask`, `cmd_backlog`, `cmd_ids` and their argument builders | P2-8 |
| `kinds` → `cli` (lazy) | `PROMPT_RUN_TIME` | P2-10 |
| `app.merge` → `pipeline`; `app.readmodel` → `loop` | private names (`_is_ancestor`, `_rev`, `_until_text`, …) | P2-11, P2-12 |

- **Tooling from P2-1 to P2-5 is reused:**
  - `scripts/move_module.py` (`move`, `split`), followed by `ruff check --fix`;
  - the legacy ratchet;
  - the full gate with `-o faulthandler_timeout=300` and an overrun watch;
  - merges into develop by compare-and-swap.

## Goals / Non-Goals

**Goals:**
- Each step is planned explicitly before code moves. A table records every top-level name of the step's modules and its target module before code moves.
- Every blocking edge above is broken by moving the function to the layer it belongs in, or by passing the dependency in as an argument. Never by widening the layer rules.
- The cuts stay mechanical and checkable: one classifier decides what is pure, what is git- or process-only, and what is orchestration.

**Non-Goals:**
- Renaming functions beyond making a private name public where another module needs it.
- Splitting a function body, except where a blocking edge sits inside one function.
- Moving tests to new folders.

## Decisions

### Decision 1: A plan step per code step, in this change

Each step starts with a task that writes a section "Cut of P2-n" into this design.md. The section is a table of every top-level name of the step's modules, its target module and its reason (the classifier group, or a blocking edge), plus the edges the step breaks. The code step follows directly; the user is asked only when the cut raises a question that the ADR, this design or the code does not answer (user decision 2026-11-12). Changes to the plan go through `openspec update`.

*Rejected:* planning all eight cuts now. The later cuts depend on the earlier ones (P2-10 depends on where P2-6 to P2-9 put things), and a plan written today would be rewritten anyway.

*Rejected:* design notes on the Beads tickets. The user wants the plan kept as OpenSpec artifacts.

### Decision 2: Cut by transitive dependency, computed by a script

A script `scripts/layer_cut.py <module> <outer modules>` lists each top-level function and class of a module with the set of outer modules it reaches, directly or through other functions of the same module. The groups decide the target:

- reaches nothing outside the stdlib and `core`, and starts no process → `core`;
- reaches only `platform` and runs git or a process → the step's adapter;
- reaches Beads → `adapters/beads` when it only wraps `bd`, `app` otherwise;
- reaches state, approval, decisions, hooks, pool or kinds → `app`.

A function the table puts against its group gives its reason in the "Cut of P2-n" section.

*Rejected:* cutting by reading. In P2-2 and P2-5 the hand cut missed lazy imports and cost two extra gates.

### Decision 3: Break blocking edges by moving the function to its caller's layer, or by passing the dependency in

In order of preference:

1. **Move the function to where its only users are.** Examples:
   - `adapters.reviewreq._read_approval` goes to `app.reviewreq`;
   - `adapters.specs._hold_epic_once` goes to `app.specs`;
   - `pool.gate_waits_with_targets` goes to `app.admission`.
2. **Move a pure name to `core`.** Examples: `approval.clean`, `approval.decision_text`, `state.OID_RE`, `gitops._ID_OK` and `cli.PROMPT_RUN_TIME`.
3. **Pass the dependency in from `app`.** Examples:
   - `adapters.gatebackends` gets a `take_remote_run` callable from `app.gate`;
   - `pool.gate_expedited(db, ticket)` becomes a flag the caller computes from the state;
   - `store.state.save_state` gets the shared-record writer and `load_state` the decision map loader. Both are typed by a protocol in `ports` and bound by `app` at start.

*Rejected:* a port and adapter pair for every edge. That is too heavy for single-use callables.

*Rejected:* letting `store` import `adapters`. It breaks ADR-0119 Decision 6.

### Decision 4: Refinements of ADR-0168's table

The ADR allows these refinements, and its tickets record why.

- **`pool` → `platform`**, not `app`. The gate adapters use its admission (`admit`, `pool_need`), and `progress`, which the ADR already puts in `platform`, imports it. Its two upward edges are cut by Decision 3.
- **`agentcli` → `app`** (`app/agentcli.py` in P2-8, `app/cli/agent.py` in P2-13), not `adapters/agentcli`. It is the inbound channel, but it calls `cli` command functions, and adapters may not import app.
- **`state` splits.** The state document goes to `store/state.py`: load, save, merge, ids, runs, pauses, questions and their normalising. The functions that read or write Beads (`_decision_tree`, `add_pending_decision`, `pending_decisions`, `decisions_text`, `memories_text`) go to `app/state_text.py`.
- **`decisions` splits.** The registry goes to `store/decisions.py`: `entry_ok`, `load_map`, `register`, `registry`, `entries`, `import_entries`, `records`, `state_of`. Record creation and life cycle go to `app/decisions.py`: `create`, `ensure_record`, `supersede`, `register_merged`, `promote_change`, `drop_change`, `accept`, `retire`, `check`, `select`, `list_lines`.

*Rejected:* keeping `pool` in `app` and moving the gate admission behind a new port. The port would carry `admit`, `pool_need`, `gate_expedited`, `estimate` and `phase`, which means the whole of `pool`.

### Decision 5: Packages where one module would be too large

These targets become packages:

- `adapters/beads/`: `__init__` keeps `BeadsTracker` and `tracker`; `bd.py` gets the old `beads`; `shared.py` gets the old `shared`.
- `adapters/git/`: `__init__` keeps `GitVcs`; the moved mechanics are grouped by theme, for example worktrees, merges and refs, with the grouping fixed in "Cut of P2-7".
- `app/kinds/`, `app/pipeline/` and `app/loop/`.
- `app/cli/`, with one module per command group and `main` in `app/cli/__init__.py`.

The existing names `beads_orch.adapters.beads.BeadsTracker` and `beads_orch.adapters.git.GitVcs` keep importing.

*Rejected:* appending about 1,400 lines to `adapters/beads.py` and about 1,500 lines to `adapters/git.py`. Both would become new monoliths.

### Decision 6: The step order stays, with the edges cut where they appear

The order P2-6 to P2-13 of ADR-0168 stays: bottom-up, so every move finds its dependencies already placed. Each step breaks the edges into the modules it moves.

- Edges into a module that moves later stay legal while that module is legacy. For example, `kinds → cli` is broken in P2-10, not P2-13.
- When P2-13 empties the legacy layer, the `legacy` entries leave `LAYERS`, and the ratchet file and its test are removed. The layer test of REQ-722 replaces them.

### Decision 7: The entry point moves last, behind a help-text comparison

P2-13 sets `orch = "beads_orch.app.cli:main"`, and `__main__.py` imports from `app.cli`. A test compares the help texts of `orch` and of every subcommand with a snapshot recorded on develop before the step (REQ-725).

*Rejected:* keeping a `cli.py` stub as the entry point. That is a shim, which ADR-0168 Decision 4 rules out.

### Invariants touched

- Moving code changes no behaviour (REQ-726). This includes:
  - no push;
  - branch moves only through `adapters.git.GitVcs.merge_into`;
  - hooks never stop the loop;
  - the gate shell as the only shell.
- After P2-7, the gate test of REQ-596 (no `update-ref` or `commit-tree` outside `adapters/git.py`) must name the `adapters/git` package instead of the file. The step changes that test together with the move.
- No Feature is added: there is no new orch.toml setting.

## Risks / Trade-offs

- **[Risk] A patch target misses after a split, and a test passes for the wrong reason.**
  - Mitigation: the P2-5 rule. A patch reaches every module that has the name (`fix_split_patches` logic in `scripts/move_module.py`).
  - Mitigation: the full suite on every step.
- **[Risk] Callables passed in from `app` are not bound in some entry path, such as a test or a sub-command.**
  - Mitigation: the store functions refuse loudly when unbound.
  - Mitigation: a unit test checks the binding after `app.cli.main` setup.
- **[Risk] A long gate hides a hang.**
  - Mitigation: faulthandler timeout and an overrun watch, as in P2-5.
- **[Risk] The CLI help changes by accident in P2-13.**
  - Mitigation: the snapshot test of Decision 7.
- **[Trade-off] Each step keeps orch drained longer.** Accepted by the user; ADR-0168 says no other change may be in flight.

## Migration Plan

- **Each step:**
  1. a plan task (the cut, written down; questions only when one comes up);
  2. a branch `chore/beads-orch-gvnro.<n>-<name>` off develop;
  3. the codemod, then hand fixes;
  4. the full gate;
  5. merge into develop by compare-and-swap;
  6. close the ticket with the check named.
- **Rollback:** revert the step's merge commit; no data changes.
- **Undrain:** only after P2-13, and only when the user says so.
- **This change folder is never planned by orch.** `orch plan --change legacy-dissolution` must not be run. The change is archived by hand after P2-13 (user decision 2026-11-11), so the `layer-boundaries` spec enters `openspec/specs`.
