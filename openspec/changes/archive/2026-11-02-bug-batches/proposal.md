# Proposal

## Why

- **Bugs never reach the ranking.** `candidates.build_input` (ADR-0025 Decision 3) puts only candidates into the ranking input: label `openspec-candidate`, no `role:` label, not held (`candidates.is_candidate`). An ordinary bug ticket (type `bug` with a `role:` label) goes straight to dispatch, one by one. Each bug is merged into `develop` with its own full merge gate. The user asked on 2026-11-01 whether the ranking sees bugs and can batch them, and said it should (`beads-orch-qgqn`).
- **Reported cost of the direct path.** The candidate reports about 13 minutes per full merge gate and 1.4 gates per bug fix on average since 2026-10-29. On 2026-11-01 there were 21 open bugs, with an estimate of 10 to 14 hours, mostly in full merge gates. These numbers come from the candidate and were not measured again for this proposal.
- **Bugs that need design are converted by hand.** On 2026-11-01 the supervisor converted `beads-orch-3ufu`, `-nmxu`, `-rfiv` and `-sk7v` from bugs into candidates by hand. User rule of 2026-11-01: a bug that would change an ADR, an architecture document, a setting or a contract becomes a P1 candidate with propose and plan. At about 20:35 the user added that orch should do this itself.
- **Untriaged backlog tickets are never looked at.** On 2026-11-01 there were 38 roleless tickets, 32 of them labelled `backlog` by `orch backlog`. Nothing ranks them and nothing dispatches them. The user asked that the triage includes them.
- **Agent and human tickets need different rights.** User, 2026-11-01 about 20:50: orch may re-prioritise, convert and batch tickets filed by agents on its own. For tickets filed by a human it keeps the human's priority and intent and only proposes. Today the only mark of an agent-filed ticket is what `cli.cmd_backlog` writes: the label `backlog` and the line `Found while working on <id>.` (a fuller origin mark is `beads-orch-ltaz`).
- **The input must stay small.** The last ranking (`p0qf`, 2026-11-01 02:53, 33 candidates) read 256k cached and 74k written tokens. Today's caps are `CANDIDATES_MAX` 100, `TEXT_MAX` 1200, `OMITTED_MAX` 300 and `INPUT_MAX` 200 000 characters. The user's low-context goal (`beads-orch-sk7v`) asks for caps and an omitted list, never full notes.
- **The saving is a hypothesis.** A bug batch merges into `develop` with one full merge gate. Its members merge into the batch's integration branch with the repo's `integration_test_command`. This change claims no gate time or gate count. The Workflow follow-up measures it, and every requirement keeps today's direct path wherever a batch does not apply.

Candidates: beads-orch-qgqn

This change takes the candidate `beads-orch-qgqn`.

## What Changes

- **Bug rows in the ranking input (REQ-499, REQ-500).** The input gains `bugs` and `omitted_bugs`. `bugs` holds the open bugs that are not part of a change and the untriaged `backlog` tickets, as short rows:
  - fields: id, database, title, priority, type, role, labels, origin (`agent` or `human`), text size, a summary of at most 300 characters, the paths of the `Files:` line and the words of the `Affects:` line;
  - never the notes and never the full description;
  - at most 80 rows. Rows over the cap are listed only by id and title. Bug rows are trimmed before candidates when the input is too large.
- **New result fields (REQ-501).**
  - `bug_batches`: 2 to 10 dispatchable bugs of one repo.
  - `batches[].bugs`: up to 10 bugs that a change batch fixes along with its candidates.
  - `triage`: the verdict `design-sized`, for any bug row.
  - `overlaps`: a bug's overlap with a candidate, a change in flight or another bug.
  - orch validates every field. A result with only bug batches or triage verdicts is a valid ranking.
- **Shown and accepted like batches (REQ-502).** `orch candidates` shows bug batches (key `bugs:<name>`), triage verdicts (key `tr:<n>`) and overlaps (no key). `--json` adds the three lists. Applying by autonomy level:
  - level 0: nothing is applied;
  - level 1: `orch candidates accept` applies the chosen keys;
  - levels 2 and 3: orch applies a bug batch or verdict itself when every ticket in it was filed by an agent. Anything that touches a human-filed ticket waits for `accept`.
- **Triage conversion (REQ-503).** Applying `design-sized` turns the ticket into a candidate:
  - removes its `role:` and `backlog` labels;
  - adds `openspec-candidate`;
  - appends a note with the reason;
  - sets priority 1 only for an agent-filed ticket.
- **Intake (REQ-504).** `orch backlog` and `orch-agent backlog` take the optional fields `files` and `affects` (`--file`, `--affects`). They are written as `Files:` and `Affects:` lines, so the triage does not need the ticket text. The bundled prompts name the fields.
- **A bug batch runs as a small change (REQ-505, REQ-506).** Applying a bug batch in a repo with `integration_branches = true`:
  - creates an epic `Bug batch <name>` and moves the members below it;
  - records a plan record of format `bugs`;
  - builds the members on the integration branch `<fix prefix>/bugs-<name>`;
  - merges the batch into the base branch once, with the full merge gate and the repo's approval rule;
  - counts that merge as a change merge, so `on_change_merged` and the pipeline (with its `release` step) start.

  Without integration branches, a bug batch is shown but never applied, and its bugs keep the direct path.
- **Bugs in a change batch (REQ-507).** The `propose` step passes a batch's bugs to the proposer as data, and the proposal names them in a `Bugs:` line. The `plan` step moves each bug that is still eligible below the change ticket, so the change builds and merges it.
- **Docs.** ADR-0097 (amends ADR-0025 Decisions 3, 4 and 7); `docs/guide/candidates.md`; `docs/architecture.md`; the security docs (REQ-499 to REQ-507, R-201); an `added` fragment.

New: the ranking input fields `bugs` and `omitted_bugs`; the ranking result fields `bug_batches`, `batches[].bugs`, `triage` and `overlaps`; the candidates state fields `bug_batches`, `triage` and `overlaps`; the accept keys `bugs:<name>` and `tr:<n>`; the plan-record format `bugs`; the options `orch backlog --file/--affects` and the `orch-agent backlog` JSON fields `files` and `affects`; the description lines `Affects:`; the proposal line `Bugs:`. No new `orch.toml` key, hook event, result-file field of work agents, or dependency.

Not breaking: an old candidates state without the new fields reads as empty lists. A ranking result without the new fields is handled as today. `orch backlog` without the new options writes the same ticket as today.

Out of scope:
- Giving a roleless `backlog` ticket a role. A ranking still never adds a `role:` label. Untriaged tickets are only shown, converted to candidates or left alone.
- Layering the ranking (one run per bug or per group) when the input grows. The Workflow follow-up measures the input size first.
- A full origin mark for tickets (`beads-orch-ltaz`). Until then the `backlog` label and the `Found while working on` line decide.
- orch filing bugs for its own operational failures (item 7 of the candidate's notes). That is a separate candidate if wanted.
- Shared overlap detection with changes in flight (`beads-orch-s8yg`). `overlaps` is only what the ranker reports, shown and never applied.

## Capabilities

### New Capabilities

- `bug-triage`:
  - The ranking input lists open bugs and untriaged backlog tickets (REQ-499).
  - Bug rows stay within the input budget (REQ-500).
  - The ranking result can batch and triage bugs (REQ-501).
  - Bug batches and verdicts are shown and applied by autonomy and origin (REQ-502).
  - A design-sized verdict turns the ticket into a candidate (REQ-503).
  - Backlog findings record files and affected contracts (REQ-504).

### Modified Capabilities

- `candidate-ranking`: "Ranking results are validated" also accepts a result whose only valid parts are bug batches or triage verdicts.
- `change-integration`: new requirements "An applied bug batch runs as a change" (REQ-505) and "A finished bug batch is merged once" (REQ-506).
- `change-pipeline`: new requirement "Bugs of a change batch go with its proposal" (REQ-507).

## Impact

- **Code:**
  - `candidates.py`: bug rows, `omitted_bugs`, validation of the new result fields, state, rows and keys, the triage and bug-batch writes, the origin rule.
  - `beads.py`: a priority update helper, if none exists.
  - `specs.py`: plan records of format `bugs`, which `sync_specs` finishes without an archive ticket.
  - `gitops.py`: the integration branch name of a bug batch.
  - `pipeline.py`: the bug-batch merge starts the pipeline. `propose` passes a batch's bugs and `plan` moves them below the change ticket.
  - `cli.py`, `agentcli.py`: `--file`, `--affects` and the JSON fields.
  - Bundled prompts: `ranker.md`, `proposer.md`, and every prompt with the `backlog` block.
  - `tests/fakes/agent`: the ranker answer can carry `bug_batches` and `triage`.
- **Tests:**
  - `tests/unit`: rows, budget, validation, keys, autonomy and origin rules, conversion writes, intake lines, branch name, plan-record finishing, the label-write AST guard.
  - `tests/integration`: `orch backlog --file --affects` against the fake `bd`.
  - `tests/e2e`: one test from a ranking with a bug batch to one change merge into the base branch.
- **Invariants:** no push, tag or new branch move is added. The bug batch's integration branch moves only through `merge_into`, like a change's. Hooks never stopping the loop is untouched. A ranking still adds no `role:` label: it removes `role:` labels on conversion, and the bug-batch epic has none. Bug text stays untrusted data: no command, path or argument comes from it except ids that orch validated against the input.
