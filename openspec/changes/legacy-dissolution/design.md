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

## Cut of P2-6

Written 2026-11-12 from `scripts/layer_cut.py` on develop c3f75801. Every top-level name of the four modules, by target; names not listed under a module's other targets go to its main target (the first line).

**`beads`** (775 lines in top-level names):

- → `adapters.beads.bd`: `_run`, `all_issues`, `bd`, `bd_close`, `bd_create`, `bd_env`, `change_members`, `claim`, `claimed`, `closed_with_labels`, `comment_add`, `create_child`, `dep_add`, `depends_transitively`, `ensure_ticket`, `find_backlog`, `find_keyed`, `find_keyed_row`, `flaky_note`, `gc`, `has_label`, `issue`, `label_add`, `label_rm`, `list_issues`, `list_probe`, `memories`, `metadata_support`, `notes_append`, `open_blockers`, `open_issues`, `read_back_metadata`, `ready`, `recover_claim`, `reopen`, `set_assignee`, `set_metadata`, `set_parent`, `set_priority`, `set_role`, `set_status`, `show_many`, `title_set`, `unset_metadata`, `write_gate_command`, `FLAKY_DESC`, `FLAKY_HEADER`, `FLAKY_MAX_TESTS`, `FLAKY_NAME_MAX`, `FLAKY_TAIL_BYTES`, `GATE_KEY`, `GC_ARGV`, `GC_TIMEOUT_S`, `GcResult`, `HOLD_LABELS`, `METADATA_FLAGS`, `ORCH_KEY_PREFIX`, `READ_SUBCOMMANDS`, `RELEASE_AFTER_KEY`, `UNMERGED_LABELS`, `_CLAIMED_BY`, `_DATE`, `_FLAKY_FENCE`, `_FLAKY_FIXED`, `_FLAKY_LEGACY`, `_FLAKY_LINEBREAK`, `_FLAKY_SUMMARY`, `_SUB_RE`, `_cache`, `_cache_owner`, `_claim_logged`, `_count`, `_counting`, `_counts`, `_counts_guard`, `_db_lock`, `_db_locks`, `_db_locks_guard`, `_flaky_name`, `_flaky_parse`, `_flaky_render`, `_fresh_local`, `_fresh_reads`, `_held`, `_holds`, `_metadata_support`, `_no_claim_flag`, `_tree_bytes`, `blocks_ids`, `is_epic`, `key_part`, `label_value`, `labels`, `missing_metadata_flags`, `one`, `open_descendants`, `pass_cache`, `related`, `role_of`, `set_counting`, `take_counts`, `backup_bytes`, `store_bytes`
- → `app.readmodel`: `find_db`
- → `core.text`: `change_value_ok`

**`shared`** (334 lines in top-level names):

- → `store.shared`: `_branch_ok`, `_entry_of`, `write`, `HISTORY_KEEP`, `MAX_BYTES`, `METADATA_KEY`, `SHARED_FIELDS`, `_ALWAYS`, `_COUNTERS`, `_dump`, `_field_ok`, `_is_int`, `_last_written`, `_logged`, `_retry`, `_review_of`, `_unsupported`, `parse`, `record_of`, `review_of`
- → `app.shared`: `adopt`, `migrate`
- → `platform.instance`: `INSTANCE_RE`, `_cache`, `_read`, `instance_id`, `known_instance_id`

**`state`** (934 lines in top-level names):

- → `store.state`: `save_state`, `load_state`, `ID_GAP`, `ID_PREFIX_RE`, `IdNumber`, `PAUSE_HORIZON`, `PAUSE_STEPS_MAX`, `QUESTION_ROUTE_AT`, `STOP_CAUSES`, `_DICT_SECTIONS`, `_DROPPED_CATEGORIES`, `_FIELD_MERGED_SECTIONS`, `_ID_SET_FIELDS`, `_MALFORMED`, `_MISSING`, `_RUN_SECTIONS`, `_State`, `_WRITE_ONCE_FIELDS`, `_all_lists_ok`, `_aware`, `_field_report`, `_id_conflicts`, `_id_set_merges`, `_is_id_set`, `_item_key`, `_merge_fields`, `_merge_id_sets`, `_merge_lists`, `_merge_record_version`, `_merge_records`, `_merge_version`, `_pause_gen`, `_saver`, `_section`, `add_run`, `counted_top`, `current_job`, `flagged`, `flagged_dbs`, `is_new`, `normalise_question`, `pause_end`, `q_format`, `remove_run`, `run_dbs`, `runs`, `valid_approval`, `_entry_conflicts`, `_merge_list_key`, `_name`, `_names`, `_q_text`, `approval_of`, `dispatch_pause`, `pause_entries`, `q_clean`, `q_display`, `reserve_ids`
- → `app.state_text`: `_decision_tree`, `add_pending_decision`, `memories_text`, `pending_decisions`, `decisions_text`, `_dbs_for`
- → `core.text`: `OID_RE`, `clean_reason`
- → `platform.statelock`: `_read_state_doc`, `_rewrite_state`, `_write_state_doc`, `take_remote_run`

**`decisions`** (541 lines in top-level names):

- → `store.decisions`: `_change_ok`, `entry_ok`, `load_map`, `register`, `ADR_RE`, `AREA_RE`, `_LINE_TEXT_MAX`, `_SHA_RE`, `_TEXT_MAX`, `_today`, `_warned`, `promote_change`, `registry`, `drop_change`, `state_of`
- → `app.decisions`: `records`, `register_merged`, `supersede`, `_line`, `_text_of`, `accept`, `check`, `create`, `ensure_record`, `entries`, `import_entries`, `list_lines`, `retire`, `select`


Why the cut differs from the plan's first sketch (Decision 4) and from ADR-0168's row "`shared` → `adapters/beads`":

- **`shared` splits three ways.** `write`, `adopt` and `migrate` read ticket records through `store.tickets`, and adapters may not import store. The record format and `write` go to `store/shared.py`. The Beads reads of `adopt` and `migrate` go to `app/shared.py`. The instance id, which `beads` needs for every `bd` call, goes to `platform/instance.py`.
- **`store.shared.write` gets its one Beads call passed in.** `app/shared.py` binds `beads.set_metadata` when it is imported, and every entry point imports it. Unbound, `write` logs once and keeps the keys for a retry; the shared record never stops the loop (ADR-0081 Decision 4).
- **The state file's I/O goes to `platform/statelock.py`.** `_read_state_doc`, `_write_state_doc` and `_rewrite_state` sit next to the lock. `take_remote_run`, the remote-run counter the gate backends need, goes with them, which breaks the edge `adapters.gatebackends` → `state` without passing anything in.
- **Pure names go to `core.text`.** `change_value_ok` (needed by the store's decision registry), `OID_RE` (needed by `adapters.reviewreq`) and `clean_reason` (needed by the state reader).
- **`find_db` goes to `app.readmodel`.** It reads `store.tickets`; its callers are `cli` and `app.readmodel`.

Edges broken in this step:

- `state` → `beads`, `shared`: the Beads functions go to `app.state_text`, and the shared write is passed in.
- `decisions` registry → `beads`: `change_value_ok` goes to core.
- `adapters.gatebackends` → `state`: through `platform.statelock`.
- `adapters.reviewreq` → `state`: `_read_approval` goes to `app.reviewreq`, `OID_RE` to core, and `key` is imported from `platform.config`.
- `beads` → `shared`: through `platform.instance`.

## Cut of P2-7

Written 2026-11-12 from `scripts/layer_cut.py` on develop 32a5f132. `gitops` (2,804 lines) splits in two:

- → `adapters/git/ops.py` (42 names): every name the classifier puts in `adapters` (it runs git and reaches only core and platform), the names `adapters/git/__init__.py` and `adapters/gate.py` use (`_head`, `ensure_base`, `_base_merge_on`, `merge_base_into`, `_change_worktree`), and every top-level name these reach inside `gitops`: `KeepError`, `PushResult`, `REPLANNED_REFS`, `RESULT_NAME`, `_DEFAULT_PREFIXES`, `_MARKER_LINE`, `_MERGE_C`, `_NO_PROMPT`, `_base_merge_on`, `_base_moved_since`, `_change_worktree`, `_common_git_dir`, `_err`, `_head`, `_marker_files`, `_review_branch_allowed`, `_tree_file`, `change_proposal_text`, `commit_all`, `commit_subject`, `create_tag`, `dirty_paths`, `ensure_base`, `ensure_excludes`, `is_clean`, `keep_replanned`, `merge_base_into`, `prune_replanned`, `push_review_branch`, `ref_dir`, `reference_dbs`, `reference_dirs`, `refresh_snapshot`, `release_worktree`, `remove_worktree`, `replanned_refs`, `sync_with_base`, `tag_exists`, `throwaway_clone`, `unmerged_paths`, `unresolved_merge`, `wt_path`.
- → `app/gitops.py`: every other name (113 names, about 1,750 lines): holds, merges, approval routing, send-backs, candidate coverage, ticket worktrees, ids, review-branch pushes. The module keeps its name, so the alias `gitops` in code and tests stays.

The adapter is a package: `adapters/git.py` becomes `adapters/git/__init__.py` (`GitVcs`, `vcs`), and its lazy `from .. import gitops` imports read `ops` instead.

Edges broken in this step:

- `adapters.specs` → `gitops.needs_human`: `_hold_epic_once` moves to `app.specs`, its only caller.
- `adapters.specs` → `gitops._ID_OK`: the name comes from `adapters.gatebackends`, where it is defined.
- `adapters.reviewreq` → `gitops.approval_tip`: already broken in P2-6 (`_read_approval` is in `app.reviewreq`).
- `adapters.git` and `adapters.gate` → `gitops`: the names they use are in `adapters/git/ops.py`.

`store/runs.py` names `gitops.change_candidates` only in a comment and has its own `_ID_OK`. The REQ-596 test (no `update-ref` or `commit-tree` outside the git adapter) names the package.

## Cut of P2-8

Written 2026-11-12 from `scripts/layer_cut.py` on develop 021bcbe6. P2-8 fixed one rule of the classifier first: a name that reaches an adapter is at least `adapters`, even without a process; before, it was suggested `platform`, which may not import an adapter.

- `agents` (1,324 lines) splits in two:
  - → `adapters/agents.py` (22 names): the process mechanics of an agent run and every top-level name they reach: `CMD_WRAPPER`, `GIT_CHECK_TIMEOUT_S`, `InstallChanged`, `POSIX_WRAPPER`, `WRAPPER_NAMES`, `_REQ76_KEYS`, `_check_install`, `_check_wrapper_part`, `_engine_snapshot`, `_engine_sweep`, `_ignored_env_keys`, `_journal_run`, `_package_files`, `_safe_classify`, `_starting`, `_strategy_call`, `_strategy_env`, `_tool_available`, `agent_wrapper_files`, `install_fingerprint`, `worktree_changed`, `write_agent_wrapper`. These cover the strategy call and environment, run classification, the run journal line, the install check and fingerprint, the wrapper files, the container-engine snapshot and sweep, and the worktree change check.
  - → `app/agents.py`: everything else, including `run_agent` and its run loop, the guarded labels (`guarded_state`, `restore_ticket`), the ticket context and the prompt assembly (`render`, `render_parts`, `role_catalog`, `repos_overview`). The classifier puts the prompt assembly in `adapters` because it reads the strategy registry, but it builds text for the app and belongs with `ticket_context` (Decision 4 of this design).
- `agentcli` → `app/agentcli.py` (whole move). It calls `cli` command functions (design Decision 4).

`ports.agent_runner` is not a fit for this cut. `run_agent` holds the labels, the approval policy and the pool admission, which are orchestration, and the adapter half has no single entry point. The port stays as it is.

## Cut of P2-9

Written 2026-11-12 from `scripts/layer_cut.py` on develop 272f8253.

- `approval` → `app/approval.py`, except `clean` and `decision_text` → `core/approval.py`. `adapters.notify` and `adapters.reviewreq` use these two. They need `clean_text`, which is pure, so `clean_text` moves from `platform/util.py` to `core/text.py`.
- `pool` → `app/pool.py`, except `Estimates` (the journal reader `progress` needs) and the journal estimate it calls (`estimate`, `ESTIMATE_MARGIN`, `ESTIMATE_WINDOW`) → `platform/estimates.py`. `progress` has an `estimate` of its own, so the two cannot share one module.
- `progress` → `platform/progress.py` (whole move).
- `candidates`, `archive`, `doctor`, `preflight` and `graph` → `app/` under their own names (whole moves).

Why `pool` goes to `app` and not to `platform` (this reverses Decision 4's first sketch and keeps ADR-0168's row):

- `pool.Admission` builds `services.admission.AdmissionManager`, and `platform` may not import `services`.
- `gate_expedited` reads the expedite marks through `app.admission`.
- `gate_waits_with_targets` reads `app.gitops.ticket_base`.

So `pool` is orchestration, and the one adapter that used it gets admission bound in instead:

- `adapters.gatebackends.run_local` asked `pool.admit(pool.pool_need(stage, db, "", gate=True, ticket=..., expedited=pool.gate_expedited(...)))`.
- Now it calls the gate admission that `app/pool.py` binds when it is imported (`bind_gate_admission`), the same pattern as the shared-record writer of P2-6.
- Every entry point imports `app/pool.py` through `app.agents`.
- Unbound, a gate starts at once and logs once, as `probe_gate` already does without a stage.

Edges broken in this step:

- `adapters.notify`, `adapters.reviewreq` → `approval`: through `core.approval`.
- `adapters.gatebackends` → `pool`: through the binding.
- `progress` → `pool`: through `platform/estimates.py`.

## Cut of P2-10

Written 2026-11-12 from the `# ---` sections of `kinds.py` and `scripts/layer_cut.py` on develop c943f7f1. `kinds` (3,817 lines) becomes the package `app/kinds/`, one module per kind:

- `app/kinds/common.py` (62 names): the escalation section (tool choice, `_Work`, `handle_unavailable`, `needs_human`, `emit`, `notify_event` and the shared effects), plus the helpers `work` uses from the plan and review sections: `ARCH_REVIEW_LABEL`, `ARCH_REVIEW_PROMPT`, `_EMPTY_TREE`, `_arch_target`, `_change_review_due`, `_clear_hiding_flags`, `_earlier_attempt`, `_restore_review_worktree`, `_review_changed`, `_review_role_for`, `_store_structural_debt`, `_tree_diff`, `work_prompt_parts`. Without these, `work`, `review` and `plan` would import each other.
- `app/kinds/work.py`: `_agent_done`, `_change_labels`, `_decide_approval`, `_fx_cannot_run`, `_fx_close_unchanged`, `_fx_escalate`, `_fx_request_review`, `_fx_retry`, `_fx_stop`, `_merge_head_is_one_base_commit`, `_plan_mitigations`, `_process_work`, `_publish_unchanged`, `_rejoin`, `_run_fix`, `process_work`
- `app/kinds/review.py`: `THREAT_EPIC_KEY`, `_change_review_parts`, `_change_review_record`, `_change_review_worktree`, `_file_new_threats`, `_fx_more_changes`, `_fx_review_cannot_run`, `_fx_review_conflict`, `_fx_review_escalate`, `_fx_review_failed`, `_fx_review_keeps_failing`, `_fx_review_stop`, `_handle_change_review`, `_hold_foreign_review`, `_int_of`, `_path_list`, `_process_change_review`, `_process_review`, `_review_parts`, `_review_ticket_still_orchs`, `_round_logged`, `_run_change_review`, `_store_review_state`, `_threat_change`, `_threat_epic`, `merge_resolution_section`, `process_review`, `review_note`, `review_prompt`, `review_prompt_parts`
- `app/kinds/plan.py`: `_answer_depends_on`, `_apply_depends_on`, `_change_epic`, `_change_paths`, `_created_ticket`, `_depend_on_in_flight`, `_drop_inherited_labels`, `_integration_paths`, `_issue_ids`, `_issue_snapshot`, `_label_replan`, `_live_created`, `_open_plan_changes`, `_paths_overlap`, `_process_meta`, `_process_meta_run`, `_replan_depends_on`, `_spec_gap`, `_spec_gap_run`, `_write_test_commands`, `meta_prompt_parts`, `process_plan`, `process_replan`, `test_command_entries`
- `app/kinds/answer.py`: `_answer_stop`, `answer_prompt_parts`, `process_answer`
- `app/kinds/rank.py`: `_RankEnd`, `_close_pending`, `_merged_candidates`, `_process_rank`, `_rank_fail`, `_rank_prompt`, `_rank_run`, `process_rank`
- `app/kinds/delegate.py`: `process_delegate`
- `app/kinds/summary.py`: `DIFF_MAX`, `DIFF_STAT_MAX`, `TICKET_LINES_MAX`, `TITLE_MAX`, `_cut`, `_run_summary`, `_summary_fail`, `_summary_inputs`, `process_summary`, `summarize`, `summary_tool_free`

Notes on the cut:

- The review kind and the change security review (ADR-0165) share one module, because `process_review` lives in the security-review section.
- The imports go one way: `answer → plan → review → work → common`; `rank` and `summary` use only `common`.
- `app/kinds/__init__.py` imports every kind module, so the `@kind` handlers and the `ticketflow` effects register when the package is imported, as they did when `kinds` was imported. It re-exports nothing; callers import from the module that defines a name.
- `PROMPT_RUN_TIME` moves from `cli` to `core.text`, which breaks the lazy edge `kinds` → `cli`.
- The lazy imports in `app/specs.py` marked "P2-10 resolves it" lose their marker, because the cycle through `kinds` is gone. `propagation` moves to the top. `events` and `merge` stay inside their functions for another reason: importing them at module level loads `app.debt`, whose features would then register for every command. That changes what `orch doctor` reports, which REQ-726 rules out.

## Cut of P2-11

Written 2026-11-12 from the `# ---` sections of `pipeline.py` and `scripts/layer_cut.py` on develop 187f0b1c. `pipeline` (3,590 lines) becomes the package `app/pipeline/`:

- `app/pipeline/run.py` (123 names): the run machinery.
  - The descriptors `Kind`, `CHANGE`, `RELEASE` and `KINDS`, with `Outcome`, `StepContext` and `run_step`.
  - Command values, the state entry, the run record, starting a run, calling a step, the requests (Decision 9), the loop step, validation and the hold ticket text.
  - Nine step helpers that these sections call: the ranking choice, `next_batch`, `next_choice`, `parked_drop_reason`, `_mark_rank`, `_drop_proposal`, `proposal_closed`, `_kept_release_values` and `_drained`.
- `app/pipeline/human.py`: the `command:`, `human:` and `close-candidates` steps, with the towncrier and tag helpers that release uses: `_FRAGMENT_SUFFIXES`, `_MINOR_TYPES`, `_RELEASE_TAG_RE`, `_bug_batch`, `_close_candidates`, `_command`, `_fingerprint`, `_has_comment`, `_human`, `_nothing_to_do`, `_towncrier_table`, `_write_log`, `fragment_dir`, `fragment_types`, `last_release`, `next_version`, `towncrier_filename`.
- `app/pipeline/release.py`: the `release` and `follow-up` steps: `_VERSIONED_TITLE_RE`, `_changelog_violation`, `_contained`, `_diff_violation`, `_fail`, `_file_follow_up`, `_follow_up`, `_follow_up_dir`, `_follow_up_done`, `_follow_up_record`, `_is_ancestor`, `_keep_release`, `_lowest_containing_tag`, `_merge_base_into_release`, `_moved`, `_rb_movable`, `_release`, `_release_back`, `_release_commit`, `_release_flow`, `_release_merge`, `_release_steps`, `_release_tag`, `_release_version`, `_towncrier_paths`, `_update_record`, `_version_follow_up`, `follow_ups`, `migrate_follow_ups`.
- `app/pipeline/propose.py`: the proposal ticket and the `propose`, `approve-proposal`, `plan`, `restart-self` and `trigger-release` steps: `_approve_proposal`, `_batch_text`, `_bug_short`, `_candidate`, `_chosen_batch`, `_create_proposal`, `_cut_text`, `_drop_dead_parked`, `_dumps`, `_expedited_ids`, `_folder_exists`, `_follow_up_applies`, `_follow_up_configured`, `_next_holds_expedited`, `_note_proposed`, `_open_priorities`, `_park_for_expedited`, `_pipeline_check`, `_pipeline_steps`, `_plan`, `_plan_bugs`, `_proposal_state`, `_proposal_target`, `_propose`, `_propose_gate`, `_record_in_flight`, `_release_applies`, `_release_check`, `_restart_self`, `_resume_parked`, `_slot_wait`, `_trigger_release`, `candidate_doc`, `expedited_batch`, `follow_up_section`, `follow_up_text`, `proposal_text`.

Notes on the cut:

- The imports go one way: `release → propose, human → run`.
- Each `hooks.step_kind(...)` registration moves next to its step. `app/pipeline/__init__.py` imports the step modules, so the built-in steps register when the package is imported, as they did when `pipeline` was imported.
- `app.merge` keeps importing the private release helpers (`_is_ancestor`, `_merge_base_into_release`, `_keep_release` and others) by name from `app.pipeline.release`. Renaming them is not part of phase 2.

## Cut of P2-12

Written 2026-11-12 from `scripts/layer_cut.py` on develop 911a875a. `loop.py` has no section markers, so the modules follow what each function does:

- `app/loop/common.py`: the pass constants and the log-once memos the other modules share. Names: `AGENTLESS_KINDS`, `BD_CALLS_EVERY_S`, `JOIN_S`, `SLICE_S`, `STALL_PASSES`, `_CHANGE_HELD`, `_DRAIN_SEEN`, `_HELD`, `_LOCK_OFFSET`, `_MERGE_BLOCKED`, `_NO_PROGRAM`, `_SLOT_WAIT`, `_SLOW_QUESTIONS`, `_TARGET_RED`, `_WAITING`.
- `app/loop/order.py`: the dispatch order (`read_ready`, `dispatchable`, `order_ready`, `dispatch_order`, `pick_ticket`, `next_ticket`), its wait texts, the program check and the `_WIP` memo. Names: `_LazyRows`, `_OpenRows`, `_WIP`, `_admission_facts`, `_dispatch_until_text`, `_full`, `_held_stage`, `_missing_programs`, `_note_room`, `_prune_expedited`, `_until_text`, `dispatch_order`, `dispatchable`, `next_ticket`, `order_ready`, `pick_ticket`, `read_ready`.
- `app/loop/housekeeping.py`: the per-pass work besides dispatch: work packages, human-task and slow-question notes, pauses, `bd gc` and call counting, the drain pass, rank triggers, the waiting summary, temp sweeps and the `_DISPATCH_HELD` memo. Names: `_DISPATCH_HELD`, `_bd_calls_tick`, `_bd_gc_due`, `_drain_pass`, `_expire_pauses`, `_flush_bd_calls`, `_log_dispatch_hold`, `_rank_triggers`, `_read_candidate`, `_run_bd_gc`, `_store_complete`, `_summarize_waiting`, `_sweep_temp`, `_unranked`, `log_slow_questions`, `notify_human_tasks`, `sync_work_packages`.
- `app/loop/recovery.py`: the instance lock and the recovery of runs a crash or restart left: orphaned and claimed tickets, orphan reviews, interrupted tickets, the progress mark and `_exec_restart`. Names: `_acquire_lock`, `_claimed_in_progress`, `_created_after`, `_exec_restart`, `_interrupted_tickets`, `_orphan_reviews`, `_orphaned_in_progress`, `_pid_alive`, `_progress_mark`, `_recover_review`, `_unchanged`.
- `app/loop/merges.py`: the merge queues and review-request sync. Names: `_clean_approvals`, `_expedite_first`, `_merge_approved`, `_merge_blocked`, `_merge_pending_ready`, `_merge_queue`, `_merge_queues`, `_merging`, `_sync_one_review_request`, `_sync_review_requests`.
- `app/loop/jobs.py`: the pool jobs (`_run_ticket_job`, `_run_merge_job`, `_run_summary_job`, `_run_pipeline_job`) and `RefusalWatch`. Names: `RefusalWatch`, `_apply_flags`, `_file_follow_ups`, `_kind_arg`, `_run_merge_job`, `_run_pipeline_job`, `_run_summary_job`, `_run_ticket_fn`, `_run_ticket_job`.
- `app/loop/run.py`: `run`, the loop itself. Names: `run`.

Notes on the cut:

- The imports go one way: `run → recovery → jobs → housekeeping, merges → order → common`. `_missing_programs` moved to `order`, the one module that reads it; with it, nothing imports back.
- `_DISPATCH_HELD` and `_WIP` are reassigned with `global`, so each lives in the one module that reassigns and reads it. The other memos are mutated in place and shared through `common`.
- `app.readmodel` keeps importing `_until_text` and the other private names by name, as P2-11 kept the release helpers. Renaming them is not part of phase 2.

## Cut of P2-13

Written 2026-11-12 from `scripts/layer_cut.py` on develop 5cf73b74. `cli` (5,053 lines) becomes the package `app/cli/`, one module per command group, by the ranges of `cli.py`:

- `app/cli/main.py`: `main`, the entry point (2 names).
- `app/cli/parser.py`: the argument parser (`build_parser`, `add_ask_args`, `add_ids_args`, `add_backlog_args`), tab completion and `completion` (45 names).
- `app/cli/common.py`: constants several command groups share (29 names).
- `app/cli/setup.py`: `orch init` and the workspace inventory (7 names).
- `app/cli/work.py`: `run`, `plan`, `spec context`, `spec constitution` (4 names).
- `app/cli/questions.py`: `ask`, `backlog`, `ids`, `decisions`, `questions`, `answer` (12 names).
- `app/cli/approve.py`: `pending`, `approve`, `notify` (9 names).
- `app/cli/status.py`: `status`, `queue`, `logs` (18 names).
- `app/cli/metrics.py`: `metrics` (14 names).
- `app/cli/control.py`: `pause`, `unpause`, `drain`, `undrain`, `expedite`, `unexpedite` (13 names).
- `app/cli/candidates.py`: `candidates` (9 names).
- `app/cli/pipeline.py`: `pipeline`, `release` (26 names).
- `app/cli/show.py`: `prompts`, `skills`, `flow`, `graph`, `config` (19 names).
- `app/cli/checks.py`: `gate run`, `secret`, `doctor` (9 names).
- `app/agentcli.py` → `app/cli/agent.py`. The `orch-agent` wrapper runs `beads_orch.app.cli.agent`.

Notes on the cut:

- Three names moved to break cycles: `_MARKER_TEXT` to `approve`, `_COMPLETERS` to `parser`, and `_note_unranked` to `candidates`. With them, `parser` imports every command group, `main` imports `parser`, and no command group imports `parser` or `main`.
- **This step departs from Decision 7.** `main` lives in `app/cli/main.py`, and the entry point is `orch = "beads_orch.app.cli.main:main"`. `__main__.py` imports it from there. A `main` in the package `__init__` would be imported in a cycle with the command modules the package imports, and the codemod cannot write an `__init__`.
- The help snapshot (`tests/unit/cli_help_snapshot.json`, REQ-725) was recorded on develop before the move. It must pass unchanged.
- After the move the legacy layer is empty, so this step also does tasks 9.4 and 9.5 (the end of the legacy layer and the docs).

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
