# Candidates and the change pipeline

Candidates are Beads issues labelled `openspec-candidate`: ideas that are not yet a change. orch ranks them, groups them into batches and carries a finished change through release and the next proposal.

1. **Ranking.** `orch candidates` shows the stored ranking, `orch candidates rank` creates a ranking ticket that the `rank` role runs. See [Candidate ranking](../extending.md#candidate-ranking-candidates-rolesrank), [ADR-0025](../adr/0025-candidate-ranking.md) and [Candidates](how/candidates.md).
2. **Batches.** Each batch is one future OpenSpec change. `orch candidates accept all|N` applies batches, and `orch candidates pin ID` keeps chosen ones on top. Pins: [ADR-0056](../adr/0056-pin-lifetime.md).
3. **The pipeline.** With a pipeline table, each finished change runs the configured steps: close candidates, `trigger-release`, commands, propose the next batch, wait for approval and plan it. See [extending](../extending.md#change-pipeline-reposdbpipeline), [ADR-0026](../adr/0026-change-pipeline.md) and [Change pipeline](how/change-pipeline.md).
4. **Held steps.** A failing step holds the pipeline with a `needs-human` ticket; see [ADR-0050](../adr/0050-release-step-holds.md).

An approved proposal runs as in [Changes](changes.md).

## Bugs in the ranking

Since [ADR-0097](../adr/0097-bug-batches.md) the ranking also sees open bugs and untriaged backlog tickets.

1. **Which tickets.** An open ticket that is no epic, no candidate, has no hold label, no parent and is in no plan record, and is either a `bug` with a `role:` label or labelled `backlog` without one.
2. **Rows.** Each row has `id`, `db`, `title`, `priority`, `type`, `role`, at most 10 `labels`, `origin`, `text_chars`, a 300-character `summary`, at most 10 `files` and the `affects` words.
3. **Caps.** At most 80 rows, sorted by priority and id; the rest go to `omitted_bugs`. The bug step (`ranker-bugs.md`, [ADR-0109](../adr/0109-rank-steps.md)) reads them; the final ranker reads none.
4. **Origin.** A `backlog` ticket whose description says `Found while working on` is `agent`, any other `human`.

## Bug batches, triage and overlaps

The bug step's result, not the final step's, carries:

- **`bug_batches`**: two to ten bugs with a role, from one repo, that merge together. Needs `integration_branches` for the repo; without it the bugs keep the direct path.
- **`fold`**: bugs folded into a candidate. After the final step orch fills each final batch's `batches[].bugs` from the folds. With `integration_branches`, the `plan` step moves each eligible member under the change.
- **`triage`**: verdict `design-sized` for a ticket that would change an ADR, architecture, a setting or a contract. Applying it adds a note, replaces the `role:` and `backlog` labels by `openspec-candidate` and sets priority 1 for an agent-filed ticket.
- **`overlaps`**: bugs touching the same files or contracts as a candidate, bug or running change. Shown only.

The accept keys are `bugs:<name>` for a bug batch and `tr:<n>` for a verdict, shown after the change batches in `orch candidates`. Overlaps have no key. By [`[candidates] autonomy`](../extending.md#autonomy-levels):

| Level | After each ranking | `orch candidates accept` |
|---|---|---|
| 0 | nothing | refused |
| 1 | nothing | the chosen keys |
| 2 and 3 | every bug batch and verdict whose tickets are all `agent`-filed | the rest; `accept all` applies everything |

A ranking never adds a `role:` label. Every key re-checks its tickets and logs `skipped` for one that no longer qualifies.

`orch candidates` shows each row's state: `applied`, `applied automatically at autonomy N (pending until the next pass)` or `needs accept`, and a footer such as `Needs accept: rows 4, 5 (2 of 6 rows).`. `--json` gives `state`, `needs_accept` and `auto`.

## Backlog files and affected contracts

`orch backlog --from <id> --title ... --file <path> --affects <word,word>` records `Files:` and `Affects:` lines (`--file` repeats); `orch-agent backlog` takes the JSON lists `files` and `affects`. They feed the bug rows.
