# ADR-0097: Bug batches and triage in the candidate ranking

Status: Accepted · Date: 2026-11-02 · Candidate `beads-orch-qgqn` · Spec `openspec/changes/bug-batches` · Amended by [ADR-0109](0109-rank-steps.md) (Decisions 2, 4 and 9: bug rows are budgeted in a separate bug step, which returns `fold`, `bug_batches`, `triage` and `overlaps`; batch bugs come from folds) and [ADR-0117](0117-work-limits.md) (Decision 8: a bug batch takes a `max_changes` slot and can wait for one) · Amends [ADR-0025](0025-candidate-ranking.md) Decision 3 (the input gains `bugs` and `omitted_bugs`), Decision 4 (new result fields; a result with only bug batches or triage verdicts is valid) and Decision 7 (writes to bugs and backlog tickets, the widened `_add_label`, the new `_remove_label`, the bug-batch epic create, the priority and parent writes) · Builds on [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (integration branches, `merge_into`), [ADR-0026](0026-change-pipeline.md) (change pipeline, `release` step), [ADR-0075](0075-parallel-changes.md) (changes in flight), [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency) and ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0109](0109-rank-steps.md) (D2, D4, D9): bug rows budgeted in a bug step; bug fields and fold from that step; batch bugs from folds; [ADR-0117](0117-work-limits.md) (D8): a bug batch takes a max_changes slot and can wait for one.

## Context

The candidate ranking of [ADR-0025](0025-candidate-ranking.md) sees only candidates: label `openspec-candidate`, no `role:` label, not held (`candidates.is_candidate`). An ordinary bug ticket (type `bug` with a `role:` label) goes straight to dispatch, one by one, and each bug merges into `develop` with its own full merge gate.

Observations (proposal "Why", all of 2026-11-01):

- **Bugs never reach the ranking.** The user asked whether the ranking sees bugs and can batch them, and said it should (`beads-orch-qgqn`).
- **Reported cost of the direct path.** The candidate reports about 13 minutes per full merge gate and 1.4 gates per bug fix on average since 2026-10-29, and 21 open bugs with an estimate of 10 to 14 hours, mostly in full merge gates. **These figures are reported by the candidate and were not measured again** for this ADR.
- **Bugs that need design are converted by hand.** The supervisor converted `beads-orch-3ufu`, `beads-orch-nmxu`, `beads-orch-rfiv` and `beads-orch-sk7v` from bugs into candidates by hand. User rule of about 20:15: a bug that would change an ADR, an architecture document, a setting or a contract becomes a P1 candidate with propose and plan. At about 20:35 the user added that orch should do this itself.
- **Untriaged backlog tickets are never looked at.** There were 38 roleless tickets, 32 of them labelled `backlog` by `orch backlog`. Nothing ranks and nothing dispatches them. The user asked that the triage includes them.
- **Agent and human tickets need different rights.** User, about 20:50: orch may re-prioritise, convert and batch tickets filed by agents on its own; for tickets filed by a human it keeps the human's priority and intent and only proposes. Today the only mark of an agent-filed ticket is what `cli.cmd_backlog` writes: the label `backlog` and the line `Found while working on <id>.` A fuller origin mark is `beads-orch-ltaz`.
- **The input must stay small.** The last ranking (`p0qf`, 02:53, 33 candidates) read 256k cached and 74k written tokens. The user's low-context goal (`beads-orch-sk7v`) asks for caps and an omitted list, never full notes.

**No saving is claimed.** A bug batch merges into the base branch with one full merge gate, and its members merge into the batch's integration branch with the repo's `integration_test_command`. Whether this saves gate time is a hypothesis. The Workflow follow-up of `openspec/changes/bug-batches/tasks.md` measures it for the first three merged bug batches (full gates and gate seconds per bug against the direct path) and measures the input size of the first ranking with bugs. Every requirement keeps today's direct path wherever a batch does not apply.

Code facts this decision fits (develop `5bee8a4b`, re-checked on `f3f39a60`):

- `candidates.build_input` reads every repo with one `bd list --all` (`_rows_of`), keeps candidate rows sorted by priority and id, calls `issue()` for the first `CANDIDATES_MAX` (100) (text cut to `TEXT_MAX` 1200), lists the rest in `omitted` (at most `OMITTED_MAX` 300), then drops candidates from the end until `input_text` is at most `INPUT_MAX` (120 000, amended from 200 000: the rendered prompt must stay below the 131 072-byte argv limit, see ADR-0025 Decision 3) characters.
- `candidates.validate` accepts only candidate ids of the input. A result without a valid batch is a failed run; the previous ranking stays.
- `candidates.apply` applies by key (`batch:<name>`, `hk:<n>`, `KEY_RE`). Every label write goes through `_add_label` (only `batch:*`), every create through `_create_candidate`; a unit test checks this with an AST walk. ADR-0025 Decision 7 lists "a write to an issue that is not an open candidate" under "Never".
- `cli.cmd_backlog` writes `details` plus `Found while working on <id>.`, labels the ticket `backlog`, gives it priority 4 and reuses an open ticket with the same title (`find_backlog`). `orch-agent backlog` fills the same arguments from stdin JSON.
- `gitops.files_paths` reads the first `Files:` line of a description.
- A ticket belongs to a change through `gitops.change_of(db, tid, s)`: the record's `tickets` map lists it, or `config.root_of(tid)` (the id prefix before the first `.`) equals the record's epic. With `integration_branches` it builds on and merges into the change's integration branch. `specs.sync_specs` finishes a record (Spec Kit straight to `specs._change_merge`, OpenSpec after an archive ticket); `_change_merge` makes the epic the merge unit (`gitops.merge_or_hold`).
- The pipeline's `in_flight` list (ADR-0075) is written only by the `plan` step (`pipeline._record_in_flight`).

This ADR takes the candidate `beads-orch-qgqn`.

Goals:
- the ranker sees every open bug and untriaged backlog ticket in a short, capped form;
- it can group bugs into batches that merge once, attach bugs to a change batch, and mark bugs that need design;
- orch converts design-sized tickets filed by agents and applies bug batches of agent-filed bugs on its own at autonomy 2 and 3; tickets filed by a human are only proposed;
- a merged bug batch can lead to a release through the existing pipeline.

Non-goals: adding a role to a roleless ticket; a second, layered ranking run; a new origin field on tickets (`beads-orch-ltaz`); overlap detection by orch (`beads-orch-s8yg`); orch filing bugs for its own operational failures.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/bug-batches`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/bug-batches). The ADDED requirements have the reserved ids REQ-499..REQ-507, each with class `spec` in the threat model's Requirement index.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-499 | The ranking input lists open bugs and untriaged backlog tickets | bug-triage | ADDED |
| REQ-500 | Bug rows stay within the input budget | bug-triage | ADDED |
| REQ-501 | The ranking result can batch and triage bugs | bug-triage | ADDED |
| REQ-502 | Bug batches and verdicts are shown and applied by autonomy and origin | bug-triage | ADDED |
| REQ-503 | A design-sized verdict turns the ticket into a candidate | bug-triage | ADDED |
| REQ-504 | Backlog findings record files and affected contracts | bug-triage | ADDED |
| REQ-505 | An applied bug batch runs as a change | change-integration | ADDED |
| REQ-506 | A finished bug batch is merged once | change-integration | ADDED |
| REQ-507 | Bugs of a change batch go with its proposal | change-pipeline | ADDED |
| — | Ranking results are validated (also valid with only bug batches or triage verdicts; existing scenarios kept) | candidate-ranking | MODIFIED |

The new risk is R-201 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-499..REQ-507, adds R-201 to the risk register and writes the threat-model section `## bug-batches surfaces (ADR-0097)`.

## Decision

### Decision 1: Bug rows are short, and their text is a summary (REQ-499)

A bug row (`candidates._bug_row(db, row) -> dict`) has exactly these fields:

- `id`, `db`, `title` (cut at 200), `priority`, `type`, `role` (the name after `role:`, or `null`);
- `labels`: at most 10 labels other than `role:*` and `batch:*`, each cut at 40;
- `origin`: `"agent"` or `"human"` (Decision 3);
- `text_chars`: the length of the description plus the notes;
- `summary`: the description cut at `BUG_SUMMARY_MAX = 300` with the `[cut by orch]` marker;
- `files`: at most 10 paths of the first `Files:` line, by the rules of `gitops.files_paths`, each cut at 200;
- `affects`: the known words of the first `Affects:` line.

Every string passes through `approval.clean` before it is cut, as for candidates. The rows come from the same `bd list --all` rows; there is no `issue()` call per bug. `candidates` must not import `gitops` (ADR-0025 Decision 1), so the `Files:` rule is copied and pinned by an equality test, as `ID_RE` is.

`candidates.is_bug_row(row, planned: set[str]) -> bool` keeps a row when:

- its status is `open`, it is not an epic, and it has no hold label;
- it is not a candidate (`is_candidate`);
- it has no parent and its id is not in `planned` (the ids of every plan record's `tickets` map in `s["specs"]`);
- it is either of type `bug` with a `role:` label, or carries `backlog` and no `role:` label.

Rows are sorted like candidates: by priority (missing or non-int last), then id, then database. At most `BUGS_MAX = 80` are kept. The rest go to `omitted_bugs` as `{"id", "db", "title"}` with the title cut at 80, at most `OMITTED_MAX`.

Rejected:
- **the candidate form with 1200 characters of description and notes,** which would add up to about 190 KB for 80 rows against the low-context goal;
- **no text at all,** which leaves the ranker only the title to judge "design-sized";
- **one `bd show` per bug,** which costs a process per bug for each ranking.

### Decision 2: Budget order: bug rows go first (REQ-500)

> **Amended by [ADR-0109](0109-rank-steps.md) (2026-11-03).** Bug rows are budgeted in the bug step only, against its own `RANK_STEP_MAX` of 51 200 bytes: bug rows move to `omitted_bugs` first, then candidate index rows, then `omitted_bugs` shrinks. Bug rows never take room from the final step.

When the input is over its cap (`INPUT_MAX`, and `RANK_PROMPT_MAX` minus the template when rendering), orch first moves bug rows from the end of `bugs` into `omitted_bugs`. Only then does it trim candidates as today, and then the omitted lists. Candidates stay the ranking's main input.

Rejected: **trimming candidates first,** which would let a bug backlog push the planned work out of the ranking.

### Decision 3: The origin rule (REQ-499, REQ-502)

`candidates.origin(row: dict) -> Literal["agent", "human"]` returns `"agent"` when the ticket carries the label `backlog` and its description contains `Found while working on `. This is what `cmd_backlog` writes for an `orch-agent backlog` call, a reviewer finding or `orch backlog --from`. Every other ticket is `"human"`. The rule lives in this one function so that `beads-orch-ltaz` can replace it.

**Known limit:** a human who runs `orch backlog --from` counts as an agent, so orch may convert or batch that ticket on its own at autonomy 2 and 3. `beads-orch-ltaz` (a full origin mark) closes the gap; until then this ADR accepts it.

Rejected: **treating every `backlog` ticket as agent-filed.** A human-filed `backlog` ticket without `--from` would lose its human protection.

### Decision 4: New result fields beside `batches` (REQ-501, modified "Ranking results are validated")

> **Amended by [ADR-0109](0109-rank-steps.md) (2026-11-03).** `bug_batches`, `triage` and `overlaps` come from the bug step's result, which also gains `fold` (a bug is part of a candidate's work). The final step's result no longer carries them: its `batches[].bugs`, `bug_batches`, `triage` and `overlaps` are ignored with one log line, and a batch's `bugs` are filled from the folds of its candidates.

The result gains three top-level fields, and a change batch may carry `bugs`:

```json
{"status": "done",
 "batches": [{"name": "doctor", "candidates": ["x-3"], "size": "S", "bugs": ["x-21"], "reason": "…"}],
 "bug_batches": [{"name": "gate-output", "bugs": ["x-30", "x-31"], "reason": "…"}],
 "triage": [{"id": "x-40", "verdict": "design-sized", "reason": "…"}],
 "overlaps": [{"id": "x-30", "with": "x-3", "reason": "…"}]}
```

`candidates.validate` checks them, logging every drop like today's drops:

- `bug_batches[].name` matches `NAME_RE` and is unique across `batches` and `bug_batches`;
- every id in `bug_batches[].bugs` and `batches[].bugs` is a bug row with a non-null `role`; `triage[].id` and `overlaps[].id` may be any bug row;
- every bug id appears at most once across `bug_batches` and `batches[].bugs` (the first wins);
- a bug batch keeps 2 to 10 bugs of one database, otherwise it is dropped;
- a change batch keeps at most 10 bugs, all from the database of its candidates;
- `verdict` is only `"design-sized"`;
- `overlaps[].with` is a candidate id, a bug id or a change epic of the input's `changes`;
- reasons are cleaned and cut at `REASON_MAX`;
- other keys get the `ignored unknown field` message.

A result is valid when at least one batch, bug batch or triage verdict survives. `Ranking` gains `bug_batches`, `triage` and `overlaps`; `entry` reads them with default `[]`, `store` saves them, and `diff` also reports bug batches.

Rejected: **a `kind` field on `batches`.** Old readers of `batches` (the pipeline's `propose`, `orch candidates --json` users) would see bug-only batches as change batches.

### Decision 5: Keys and the autonomy rule (REQ-502)

The accept keys are `bugs:<name>` and `tr:<n>`, with `KEY_RE` extended. `overlaps` have no key and only inform. `orch candidates` shows the rows `bugs:<name>` after the change batches, then `tr:<n>`, then housekeeping; overlaps are lines without a key; `--json` adds the three lists.

| Level | After each stored ranking (`process_rank`) | `orch candidates accept` |
|---|---|---|
| 0 | nothing | refused, as today |
| 1 | nothing | the chosen keys |
| 2 and 3 | every bug batch and verdict whose tickets all have `origin == "agent"` | the rest; `accept all` applies them all |

The bugs of a change batch are applied by the pipeline (Decision 9), not by a key.

Rejected: **applying bug batches only by `accept`.** That keeps the hand work the user asked orch to take over (2026-11-01, about 20:35).

### Decision 6: Conversion writes, and the widened write guard (REQ-503)

`tr:<n>` first re-checks the ticket with `issue(db, id)`: open, no hold label, no parent, not in a plan record's `tickets` map, not a candidate, and not started (no ticket state with a `branch`). A failure skips the key with `candidates: tr:<n> skipped: <id> <reason>`. Then, in this order:

1. append the note `Triaged as design-sized by candidate ranking <tid>: <reason>` (`beads.notes_append`) unless the notes already hold that first line;
2. remove every `role:*` label and `backlog` (`_remove_label`);
3. add `openspec-candidate` (`_add_label`);
4. set priority 1 (`bd update <id> --priority 1`, a helper in `beads.py`) when `origin` is `agent`; a human ticket keeps its priority.

The order makes a repeat a no-op, and a failure after step 1 loses no reason.

The write guard (ADR-0025 Decision 7) is widened, and the AST guard covers every function below:

- `_add_label(db, tid, label)` allows `batch:[a-z0-9][a-z0-9-]{0,39}` and exactly `openspec-candidate`; anything else raises `ValueError`;
- new `_remove_label(db, tid, label)` allows only `role:*`, `backlog` and `batch:*`;
- the priority helper and the parent write (`bd update <id> --parent <epic>`, Decisions 7 and 9) are the only other `bd update` writes in `candidates.py`.

A ranking still never adds a `role:` label.

Rejected: **closing the bug and creating a new candidate.** Links, history and the ids the user knows would be lost.

### Decision 7: A bug batch is a plan record of format `bugs` (REQ-505)

`bugs:<name>` needs `integration_branches(db)`. Without it, orch logs `candidates: bugs:<name> skipped: <db> has no integration branches`, writes nothing, and the key stays unapplied; its bugs keep the direct path.

With it, orch re-checks each member like Decision 6 and also requires its `role:` label. It drops members that fail (logged) and skips the batch when fewer than 2 remain. Then:

1. reuse an open epic titled `Bug batch <name>` in the database, else create it through a third private create function (`_create_bug_epic(db, name, prio) -> str`: type `epic`, no labels, no parent, priority = the best member priority);
2. `bd update <bug> --parent <epic>` for each member;
3. record `s["specs"]["<db>:bug-batch/<name>"] = {"format": "bugs", "tickets": {<id>: [] …}, "epic": <epic>, "integration": True}` and save state; then append the key to `applied`.

The members keep their role, `TEST:` line and attempts. The existing change-integration rules build them on the integration branch and merge each with `integration_test_command`.

**Membership rule.** A reparented bug keeps its id: `bd update --parent` does not rename `x-30` to `<epic>.n`. So a bug batch member, and a bug planned into a change (Decision 9), is a member through the plan record's `tickets` map (`gitops.change_of` finds it there), never through the id prefix (`config.root_of`). Every reader that asks "which change does this ticket belong to" must go through `change_of` or the `tickets` map; code that tests `root_of(tid) == epic` alone does not see these members.

Rejected:
- **one merged ticket for the whole batch, with one agent fixing all bugs.** Its `TEST:` line would have to be composed from several tickets' text, and one failure would send back every fix;
- **running bug batches without integration branches,** where nothing merges once.

### Decision 8: Finishing and the integration branch name (REQ-505, REQ-506)

*Amendment 2026-11-05:* amended by [ADR-0117](0117-work-limits.md) Decisions 1, 3, 4 and 6: in a repo with a pipeline, a bug batch takes a `max_changes` slot ("takes no `max_changes` slot" below no longer holds); when the slots are full it is applied with `"slot": "waiting"` and its members wait until a slot is granted by priority, unless an expedite mark covers it.

The integration branch of a `bugs` record is `<fix prefix>/bugs-<name>`, where the fix prefix is `[general.branch_prefixes] fix` (default `fix`). The `bugs-` part keeps it apart from ticket branches and change branches.

`specs.sync_specs` treats format `bugs` like Spec Kit: no archive ticket, then `_change_merge`, which merges the epic into the base branch once, with the full merge gate and the repo's approval rule. Every reader that opens a change folder (`record_plan`, `delta`, `prompt_section`, `format_on_base`) skips format `bugs`.

After the merge, orch counts it as a change merge named `bugs-<name>`. That starts `on_change_merged` and the pipeline. Steps without work for a bug batch log `<step>: nothing to do for bug batch <name>` and pass: `close-candidates` (no candidates) and `follow-up` (no `tasks.md`). `release` releases the members' changelog fragments. A bug batch is not a pipeline-planned change and takes no `max_changes` slot (ADR-0075).

Rejected: **a separate pipeline kind for bug batches.** It would duplicate release, install and restart.

### Decision 9: Bugs of a change batch (REQ-507)

> **Amended by [ADR-0109](0109-rank-steps.md) (2026-11-03).** A change batch's `bugs` come from the bug step's folds of its candidates (candidate and fold order, at most 10), not from the final ranker. `propose` and `plan` handle them as below.

`propose` adds the batch's bug rows as `bugs` to the batch JSON of the proposer prompt, under the existing untrusted-data heading. `proposer.md` asks for a `Bugs: <id>, <id>` line and asks not to plan tasks for those bugs; its first line is unchanged.

`plan` re-checks each bug like Decision 7. With integration branches it runs `bd update <bug> --parent <change ticket>` and adds the bug to the change's plan record `tickets` map (`tickets[<bug>] = []`), so `change_of` finds it (Decision 7, membership rule). A bug that fails the check is logged and keeps the direct path. Without integration branches, `plan` moves nothing and logs this.

Rejected: **closing the bugs at `close-candidates`.** A bug would be closed without its fix being merged.

### Intake (REQ-504)

`orch backlog` gains `--file` (repeatable) and `--affects` (comma-separated); `orch-agent backlog` gains the JSON fields `files` (list of strings) and `affects` (list of strings). `cmd_backlog` checks them and writes the lines `Files: …` and `Affects: …` after the details and before `Found while working on`; a bad value exits 2 naming the field. The dedup rule is unchanged. Every bundled prompt with the `backlog` block names the two optional fields, keeping the stdin form.

## Invariants

- **No push, tag or new branch move.** The bug batch's integration branch is created and merged through the existing change-integration code, and moves only through `gitops.merge_into`. The base branch moves only by the existing change merge.
- **Hooks never stop the loop.** No new hook event.
- **No `role:` label from a ranking.** The guard is widened only for `openspec-candidate`, for removals and for the epic create, priority and parent writes (Decision 6). The bug-batch epic has no labels.
- **Untrusted text.** Bug text reaches only the ranker and proposer prompts, as data under the existing headings. orch acts only on ids it validated against the input and on its own fixed texts. `Files:` and `Affects:` lines are parsed, never executed, and never become an argument other than as validated display data.
- **No runtime dependency** (ADR-0004).

## Rejected alternatives

Each decision lists its own. Across the change:

- **A layered ranking** (one run per bug or group): not before the Workflow follow-up has measured the input.
- **A new origin field on tickets now:** that is `beads-orch-ltaz`; this change keeps the rule in one function.
- **Overlap detection by orch:** `beads-orch-s8yg`; `overlaps` is only what the ranker reports, shown and never applied.

## Consequences and risks

- **New (contract changes):**
  - ranking input fields `bugs`, `omitted_bugs`;
  - ranking result fields `bug_batches`, `batches[].bugs`, `triage`, `overlaps`;
  - candidates state fields `bug_batches`, `triage`, `overlaps`;
  - accept keys `bugs:<name>`, `tr:<n>`;
  - plan-record format `bugs` with key `<db>:bug-batch/<name>`;
  - `orch backlog --file/--affects` and the `orch-agent backlog` JSON fields `files`, `affects`;
  - the description line `Affects:`; the proposal line `Bugs:`.

  No new `orch.toml` key, hook event, work-agent result-file field or dependency. The fragment is `added`.
- **Not breaking.**
- **Migration (affected workspaces: none need to act):**
  - a candidates state without `bug_batches`, `triage` or `overlaps` reads as empty lists;
  - old ranking results stay valid;
  - plan records without `format: "bugs"` are unchanged;
  - `orch backlog` without the new options writes the same ticket as today;
  - nothing in `orch.toml` changes. A workspace at autonomy 2 or 3 starts applying agent-only bug batches and verdicts after the upgrade; a workspace that does not want that sets `autonomy = 1`.
- **R-201: the ranker batches or converts the wrong tickets.** A bad verdict turns a small bug into a candidate; a bad batch delays one bug behind another's failing gate. Mitigations: human-filed tickets are only proposed; every write re-checks the ticket; conversion keeps the ticket, its links and a note with the reason; a member's failing gate holds only that member (existing rules); level 0 applies nothing.
- **Origin misclassified.** Decision 3's known limit; `beads-orch-ltaz` closes it.
- **Input size.** 80 rows of about 800 characters add up to about 64 000 characters. This is estimated, not measured; the Workflow follow-up measures the first ranking with bugs.
- **Long-lived integration branch.** A stuck member holds the batch. The existing hold and resolve rules of change integration apply.
- **No saving claimed** (see Context); the Workflow follow-up measures it.

## Implementation guidance

The tasks of `openspec/changes/bug-batches/tasks.md` cut the work. No new module; `docs/architecture.md` gets the new functions in the module map (docs ticket).

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; `docs/security/threat-model.md`, `security-requirements.md`, `risk-register.md` (R-201) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Input | `candidates.origin(row) -> Literal["agent", "human"]`, `is_bug_row(row, planned: set[str]) -> bool`, `_bug_row(db, row) -> dict`, `BUGS_MAX = 80`, `BUG_SUMMARY_MAX = 300`; `build_input` fills `bugs`, `omitted_bugs` | 1, 2, 3 | `tests/unit/test_candidates_input.py` (`test_req499_…`, `test_req500_…`) |
| Validation, state | `candidates.validate`, `Ranking`, `entry`, `store`, `diff` | 4 | `tests/unit/test_candidates_validate.py`, `tests/unit/test_candidates_state.py` (`test_req501_…`) |
| Prompt, fake | `prompts/ranker.md` section "Bugs" (first line unchanged); `tests/fakes/agent` ranker answer | 4 | `tests/unit/test_candidates_rank_kind.py`, `tests/e2e/test_candidate_ranking.py` |
| Rows, keys, autonomy | `candidates.rows`, `KEY_RE`, `process_rank`, `cli` `candidates`/`accept` | 5 | `tests/unit/test_candidates_rows.py`, `tests/integration/test_candidates_cli.py` (`test_req502_…`) |
| Conversion, guard | `candidates.apply` for `tr:<n>`; `_add_label`, `_remove_label`; priority helper in `beads.py` | 6 | `tests/unit/test_candidates_guard.py`, `tests/integration/test_candidates_apply.py` (`test_req503_…`) |
| Intake | `cli.add_backlog_args`, `cmd_backlog`, `agentcli`; `backlog` blocks of `prompts/*.md` | Intake | `tests/integration/test_req_agent_stdin.py`, `tests/integration/test_prompts.py` (`test_req504_…`) |
| Bug batch apply | `candidates.apply` for `bugs:<name>`; `_create_bug_epic` | 7 | `tests/unit/test_candidates_guard.py`, `tests/integration/test_candidates_apply.py` (`test_req505_…`) |
| Finish, merge | `gitops` branch name; `specs.sync_specs` and folder readers; `pipeline` no-op steps and change-merge start | 8 | `tests/unit/test_specs.py`, `tests/unit/test_pipeline_candidates.py`, `tests/unit/test_pipeline_follow_up.py`, `tests/e2e/test_req_change_merge.py` (`test_req506_…`) |
| Change batch bugs | `pipeline` `propose` and `plan` (parent write and `tickets` map); `prompts/proposer.md` | 9 | `tests/unit/test_pipeline_batch.py`, `tests/unit/test_pipeline_proposal.py`, `tests/unit/test_proposer_prompt.py`, `tests/e2e/test_pipeline_propose.py` (`test_req507_…`) |
| Flow | one loop test from a ranking with a bug batch to one change merge | 7, 8 | `tests/e2e/test_bug_batches.py` |

Error paths: a dropped result element logs its reason and never fails the run unless nothing valid remains (Decision 4). A failed re-check skips the key or member with a log line naming the id. A failed `bd` write logs `candidates: <key> failed: <type>`, does not record the key, and continues with the next key (ADR-0025 Decision 7). A bad `--file`/`--affects` value exits 2 naming the field.

Tickets touching the label guard and the writes (Decisions 6, 7, 9), the result validation (Decision 4) and the intake parsing are `security-sensitive`.
