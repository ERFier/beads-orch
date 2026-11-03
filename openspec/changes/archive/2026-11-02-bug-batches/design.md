# Design

## Context

Code facts this design fits (`develop` at 5bee8a4b):
- `candidates.build_input` reads every repo with one `bd list --all` (`_rows_of`). It keeps candidate rows (`is_candidate`) sorted by priority and id, calls `issue()` for the first `CANDIDATES_MAX` (100) of them (`_detail`, text cut to `TEXT_MAX` 1200), and lists the rest in `omitted` (at most `OMITTED_MAX` 300). It then drops candidates from the end until `input_text` is at most `INPUT_MAX` (200 000) characters.
- `candidates.validate` accepts only candidate ids of the input (`open_where`). A result without a valid batch is a failed run, and the previous ranking stays.
- Applying happens in `candidates.apply` by key (`batch:<name>`, `hk:<n>`, `KEY_RE`). Every label write goes through `_add_label`, which allows only `batch:*`, and every create goes through `_create_candidate`. A unit test checks this with an AST walk. ADR-0025 Decision 7 lists "a write to an issue that is not an open candidate" under "Never".
- `cli.cmd_backlog` writes `details` plus `Found while working on <id>.`, labels the ticket `backlog`, gives it priority 4, and reuses an open ticket with the same title (`find_backlog`). `orch-agent backlog` fills the same arguments from stdin JSON (`agentcli`, ADR-0008).
- `gitops.files_paths` reads the first `Files:` line of a description. The worker prompt and the shared merge-gate failure rule already use it.
- A ticket belongs to a change when a plan record in `state["specs"]` lists it or when it lies below the record's epic. With `integration_branches`, it then builds on and merges into `<feature prefix>/<change name>`. `specs.sync_specs` finishes a record: Spec Kit records go straight to `_change_merge`, while OpenSpec records first get an archive ticket. `_change_merge` makes the epic the merge unit (`gitops.merge_or_hold`).
- This repo has `integration_branches = true`, an `integration_test_command` with `--orch-affected`, `[candidates] autonomy = 3`, `on_change_merged = true`, and pipeline steps `close-candidates`, `release`, `command:install`, `restart-self`, `follow-up`, `propose`, `plan`.

Security contracts touched: the security model of `docs/architecture.md` (ticket and agent text never becomes code or arguments) and the ADR-0025 ranking invariants (no `role:` label written, writes only after a re-check).

## Goals / Non-Goals

Goals:
- The ranker sees every open bug and untriaged backlog ticket in a short, capped form.
- It can group bugs into batches that merge once, attach bugs to a change batch, and mark bugs that need design.
- orch converts design-sized tickets filed by agents and applies bug batches of agent-filed bugs on its own at autonomy 2 and 3. Tickets filed by a human are only proposed.
- A merged bug batch can lead to a release through the existing pipeline.

Non-goals:
- Adding a role to a roleless ticket.
- A second, layered ranking run.
- A new origin field on tickets (`beads-orch-ltaz`).
- Overlap detection by orch (`beads-orch-s8yg`).

## Decisions

### Decision 1: Bug rows are short, and their text is a summary

A bug row has these fields:
- `id`, `db`, `title` (cut at 200), `priority`, `type`, `role` (the name after `role:`, or null);
- `labels`: at most 10 labels other than `role:*` and `batch:*`, each cut at 40;
- `origin`;
- `text_chars`: the length of the description plus the notes;
- `summary`: the description cut at 300 with the `[cut by orch]` marker;
- `files`: at most 10 paths of the first `Files:` line, through `gitops.files_paths` rules, each cut at 200;
- `affects`: the known words of the first `Affects:` line.

The rows come from the same `bd list --all` rows. There is no `issue()` call per bug. orch keeps a row when:
- its status is `open`, it is not an epic, and it has no hold label;
- it is not a candidate;
- it has no parent and no plan record lists it;
- it is either of type `bug` with a `role:` label, or carries `backlog` and no `role:` label.

Rows are sorted like candidates: by priority, then id, then database. At most `BUGS_MAX` = 80 are kept. The rest go to `omitted_bugs`: id, database and title cut at 80, at most `OMITTED_MAX`.

Rejected:
- the candidate form with 1200 characters of description and notes, which would add up to about 190 KB for 80 rows against the low-context goal;
- no text at all, which leaves the ranker only the title to judge "design-sized";
- one `bd show` per bug, which costs a process per bug for each ranking.

### Decision 2: Budget order: bug rows go first

When `input_text` is over `INPUT_MAX`, orch first moves bug rows from the end into `omitted_bugs`. Only then does it trim candidates as today, and then the omitted lists. Candidates stay the ranking's main input.

Rejected: trimming candidates first, which would let a bug backlog push the planned work out of the ranking.

### Decision 3: The origin rule

`origin` is `agent` when the ticket carries `backlog` and its description contains `Found while working on `. This is what `cmd_backlog` writes for an `orch-agent backlog` call, a reviewer finding or `orch backlog --from`. Every other ticket is `human`. The rule lives in one function, `candidates.origin(row)`, so `beads-orch-ltaz` can replace it.

Rejected: treating every `backlog` ticket as agent-filed. A human-filed `backlog` ticket without `--from` would lose its human protection.

Known limit: a human who runs `orch backlog --from` counts as an agent. The ADR records this, and `ltaz` closes the gap.

### Decision 4: New result fields beside `batches`

The result gains three fields:
- `bug_batches`: `{name, bugs, reason}`;
- `triage`: `{id, verdict, reason}`, where `verdict` is only `design-sized`;
- `overlaps`: `{id, with, reason}`.

A change batch may also carry `bugs`. Validation, with every drop logged like today's drops:
- `bug_batches` names use `NAME_RE` and are unique across `batches` and `bug_batches`;
- every bug id is a bug row with a `role` (`with` and `triage` ids may be any bug row);
- every id appears at most once across `bug_batches` and `batches[].bugs`;
- a bug batch keeps 2 to 10 bugs of one database, and otherwise it is dropped;
- a change batch keeps at most 10 bugs, all from the database of its candidates;
- `with` is a candidate id, a bug id or a change epic of the input's `changes`;
- reasons are cut at `REASON_MAX`.

A result is valid when at least one batch, bug batch or triage verdict survives.

Rejected: a `kind` field on `batches`. Old readers of `batches` (the pipeline's `propose`, `orch candidates --json` users) would see bug-only batches as change batches.

### Decision 5: Keys and the autonomy rule

The accept keys are `bugs:<name>` and `tr:<n>`, with `KEY_RE` extended. `overlaps` have no key and only inform. Applying by level:
- level 0: nothing is applied;
- level 1: only `accept` applies;
- levels 2 and 3: after storing a ranking, orch applies every bug batch and verdict whose tickets are all `agent`, and leaves the rest for `accept`. `accept all` applies them all.

The bugs of a change batch are applied by the pipeline (Decision 9), not by a key.

Rejected: applying bug batches only by `accept`. That keeps the hand work the user asked orch to take over (2026-11-01 20:35).

### Decision 6: Conversion writes, and the widened write guard

`tr:<n>` first re-checks the ticket: open, no hold label, no parent, not in a plan record, and not started (no ticket state with a branch). It then:
1. appends the note `Triaged as design-sized by candidate ranking <tid>: <reason>` unless the notes already hold that first line;
2. removes every `role:*` label and `backlog`;
3. adds `openspec-candidate`;
4. sets priority 1 when `origin` is `agent`.

The order makes a repeat a no-op, and a failure after step 1 loses no reason.

`_add_label` allows `batch:*` and exactly `openspec-candidate`. A new `_remove_label` allows only `role:*`, `backlog` and `batch:*`. The AST guard covers both. A ranking still never adds a `role:` label.

Rejected: closing the bug and creating a new candidate. Links, history and the ids the user knows would be lost.

### Decision 7: A bug batch is a plan record of format `bugs`

`bugs:<name>` needs `integration_branches(db)`. Without it, orch logs `candidates: bugs:<name> skipped: <db> has no integration branches` and records nothing. The key stays unapplied.

With it, orch first re-checks each member like Decision 6, also requiring its `role:` label. It drops members that fail, and skips the batch when fewer than 2 remain. It then:
1. reuses or creates the epic `Bug batch <name>`, type epic, no labels, priority = the best member priority;
2. runs `bd update <bug> --parent <epic>` for each member;
3. records `state["specs"]["<db>:bug-batch/<name>"] = {"format": "bugs", "tickets": {<id>: []…}, "epic": <epic>, "integration": True}`.

The members keep their role, `TEST:` line and attempts. The existing rules then build them on the integration branch and merge each one with `integration_test_command`.

Rejected:
- one merged ticket for the whole batch, with one agent fixing all bugs. Its `TEST:` line would have to be composed from several tickets' text, and one failure would send back every fix;
- running bug batches without integration branches, where nothing merges once.

### Decision 8: Finishing and the integration branch name

The integration branch of a `bugs` record is `<fix prefix>/bugs-<name>`, where the fix prefix comes from `[general.branch_prefixes] fix` with default `fix`. The `bugs-` part keeps it apart from ticket branches and change branches.

`sync_specs` treats format `bugs` like Spec Kit: no archive ticket, then `_change_merge`. Every reader that opens a change folder (`record_plan`, `delta`, `prompt_section`, `format_on_base`) skips format `bugs`.

After the merge, orch counts it as a change merge with the change name `bugs-<name>`. That starts `on_change_merged` and the pipeline. Steps without work for a bug batch log `<step>: nothing to do for bug batch <name>` and pass:
- `close-candidates`, because a bug batch has no candidates;
- `follow-up`, because a bug batch has no `tasks.md`.

`release` releases the members' changelog fragments.

Rejected: a separate pipeline kind for bug batches. It would duplicate release, install and restart.

### Decision 9: Bugs of a change batch

`propose` adds the batch's bug rows as `bugs` to the batch JSON of the proposer prompt, under the existing untrusted-data heading. `proposer.md` asks for a `Bugs:` line and asks not to plan tasks for those bugs.

`plan` re-checks each bug like Decision 7, then runs `bd update <bug> --parent <change ticket>`. A bug that fails the check is logged and keeps the direct path. Without integration branches, `plan` moves nothing and logs this. Below the change ticket, a bug counts as part of the change under the existing rule.

Rejected: closing the bugs at `close-candidates`. A bug would be closed without its fix being merged.

## Invariants

- **No push, tag or new branch move.** The bug batch's integration branch is created and merged through the existing change-integration code, only through `merge_into`.
- **Hooks never stop the loop.** No new hook event.
- **No `role:` label from a ranking.** The guard is widened only for `openspec-candidate` and for removals (Decision 6).
- **Untrusted text.** Bug text reaches only the ranker and proposer prompts, as data under the existing headings. orch acts only on ids it validated against the input and on its own fixed texts. `Files:` and `Affects:` lines are parsed, not executed.

## Risks / Trade-offs

- **R-201: the ranker batches or converts the wrong tickets.** A bad verdict turns a small bug into a candidate. A bad batch delays one bug behind another's failing gate.
  - Mitigations:
    - human-filed tickets are only proposed;
    - every write re-checks the ticket;
    - conversion keeps the ticket, its links and a note with the reason;
    - a member's failing gate holds only that member (existing rules);
    - level 0 applies nothing.
- **Origin misclassified.** See Decision 3. `ltaz` closes it.
- **Input size.** 80 rows of about 800 characters add up to about 64 000 characters. This is estimated, not measured. The Workflow follow-up measures the input of the first ranking with bugs.
- **Long-lived integration branch.** A stuck member holds the batch. The existing hold and resolve rules of change integration apply.

## Migration

- Candidates state without `bug_batches`, `triage` or `overlaps` reads as empty lists.
- Old ranking results stay valid.
- Plan records without `format: "bugs"` are unchanged.
- Nothing in `orch.toml` changes.
