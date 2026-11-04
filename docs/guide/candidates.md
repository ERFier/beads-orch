# Candidates and the change pipeline

Candidates are Beads issues labelled `openspec-candidate`: ideas that are not yet a change. orch can rank them, group them into batches and carry a finished change through release and the next proposal.

1. **Ranking.** `orch candidates` shows the stored ranking, `orch candidates rank` creates a ranking ticket that the `rank` role runs. See [Candidate ranking](../extending.md#candidate-ranking-candidates-rolesrank), [Candidate ranking](../architecture.md#candidate-ranking) and [ADR-0025](../adr/0025-candidate-ranking.md). Expediting or pinning a candidate that no ranking holds yet requests a ranking at the next poll, once per id. The mechanism is in [Candidates](how/candidates.md).
2. **Batches.** Each batch is one future OpenSpec change. `orch candidates accept all|N` applies batches, and `orch candidates pin ID` keeps chosen ones on top. With tab completion, `orch candidates accept` offers the row numbers of the ranking and `all`, each with its row's action (see [Tab completion](../adr/0077-completion-ids.md)). How far orch writes on its own is set by [Autonomy levels](../extending.md#autonomy-levels); pins are in [ADR-0056](../adr/0056-pin-lifetime.md).
3. **The pipeline.** With a pipeline table, each finished change runs the configured steps: close candidates, `trigger-release` (which asks the release pipeline for a run), commands, propose the next batch, wait for approval and plan it. `orch pipeline` shows and steers it. See [Change pipeline](../../README.md#change-pipeline), [Change pipeline](../extending.md#change-pipeline-reposdbpipeline), [Change pipeline](../architecture.md#change-pipeline) and [ADR-0026](../adr/0026-change-pipeline.md). The mechanism is in [Change pipeline](how/change-pipeline.md).
4. **Held steps.** A failing step holds the pipeline with a `needs-human` ticket; see [ADR-0050](../adr/0050-release-step-holds.md).

Once a proposal is approved the change runs as in [Changes](changes.md).

## Bugs in the ranking

Since [ADR-0097](../adr/0097-bug-batches.md) the ranking also sees open bugs and untriaged backlog tickets, not only candidates.

1. **Which tickets.** An open ticket that is not an epic, is not already a candidate, has no hold label, no parent and is not a member of a plan record, and is either of type `bug` with a `role:` label or labelled `backlog` without a `role:` label.
2. **Rows.** Each bug row has `id`, `db`, `title`, `priority`, `type`, `role`, at most 10 `labels`, `origin` (`agent` or `human`), `text_chars`, a `summary` of the description cut at 300 characters, at most 10 `files` and the `affects` words. The ranker never queries `bd`.
3. **Caps.** At most 80 rows are sent, sorted by priority and id; the rest are listed by id and title in `omitted_bugs`. When the input is over its budget, bug rows are dropped before candidates are.
4. **Origin.** A ticket labelled `backlog` whose description says `Found while working on` counts as `agent`; every other ticket counts as `human`.

## Bug batches, triage and overlaps

The ranking result can carry three more lists next to `batches`:

- **`bug_batches`**: two to ten bugs with a role, from one repo, that merge together. Applying one needs `integration_branches` for the repo; without it the key is skipped and the bugs keep the direct path. See [Bug batch](changes.md#a-bug-batch).
- **`batches[].bugs`**: bugs attached to a change batch. The proposer is told about them. With `integration_branches` for the repo, the `plan` step moves each member under the change after re-checking that it is still eligible; an ineligible bug, or a repo without `integration_branches`, keeps the direct path and the skip is logged.
- **`triage`**: the verdict `design-sized` for a ticket that would change an ADR, an architecture document, a setting or a contract. Applying it keeps the ticket, adds a note with the reason, replaces its `role:` and `backlog` labels by `openspec-candidate` and, for an agent-filed ticket, sets priority 1. A human-filed ticket keeps its priority.
- **`overlaps`**: bugs that touch the same files or contracts as a candidate, bug or running change. They are only shown, never applied.

The accept keys are `bugs:<name>` for a bug batch and `tr:<n>` for a verdict, shown after the change batches in `orch candidates`. Overlaps have no key. What happens on its own depends on [`[candidates] autonomy`](../extending.md#autonomy-levels):

| Level | After each ranking | `orch candidates accept` |
|---|---|---|
| 0 | nothing | refused |
| 1 | nothing | the chosen keys |
| 2 and 3 | every bug batch and verdict whose tickets are all `agent`-filed | the rest; `accept all` applies everything |

A ranking never adds a `role:` label. Every key re-checks its tickets first and logs `skipped` when one no longer qualifies.

`orch candidates` shows each row's state: `applied`; `applied automatically at autonomy N (pending until the next pass)` for a row orch applies by itself at this level; or `needs accept`. Its footer names the rows that need accept, for example `Needs accept: rows 4, 5 (2 of 6 rows).`. At autonomy 0 the footer says that `accept` is refused. `orch candidates --json` gives the same as `state`, `needs_accept` and `auto` on each row.

## Backlog files and affected contracts

`orch backlog --from <id> --title ... --file <path> --affects <word,word>` records `Files:` and `Affects:` lines in the finding; `--file` can be repeated. `orch-agent backlog` takes the same as the JSON fields `files` and `affects`, both lists of strings. A bad value exits 2 and names the field. These lines feed the `files` and `affects` of a bug row. Without the options the ticket is written as before.
