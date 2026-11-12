# How orch uses Beads

orch keeps no ticket store of its own. Every ticket, question, review and finding is an issue in a Beads database, and every `bd` call goes through one module, `adapters/beads/bd.py`. This page follows the path from a repo to its tickets; the sections it links to hold the details.

## One database per repo

Each repo in `orch.toml` has its own Beads database, and the loop reads them one after the other, the system repo first. Dispatch ordering applies within each repo, and repos are considered in configured order, so an earlier repo can take precedence over a later one. In single-repo mode the one database plays both levels. See [Flow](architecture.md#flow) for the loop and its single-repo mode.

## Roles decide who works on a ticket

A ticket without a `role:` label is never dispatched; the label routes it to a role of `orch.toml`, and the role names the tool and the prompt. [Prompt reference](reference/prompts.md) lists the bundled prompts, and [Role catalog and cross-family reviews](architecture.md#role-catalog-and-cross-family-reviews) explains how roles pair up.

## Holds keep orch away from a ticket

A hold is a label that orch reads before it picks a ticket: `needs-human`, `awaiting-review`, `ready-to-merge` and `awaiting-repo`. An open sub-ticket also holds its parent. The [Label reference](reference/labels.md#labels) lists each label with who sets it and what you may change by hand. orch restores a hold or role label that an agent changed during its run ([Agent contract](architecture.md#agent-contract)).

## orch's record and claims

orch writes each ticket's shared record to the Beads metadata key `orch` (ADR-0081): JSON text with `v` 1, the attempt counters, `history`, `findings`, `branch` and, on a review ticket, `review_of`. Show it with `bd show <id> --json` (`metadata.orch`). Do not edit it by hand: orch never lowers a counter below its local copy and ignores a `branch` or `review_of` that does not fit the ticket. `state.json` stays the local copy ([State](architecture.md#state)).

orch claims every ticket it runs with `bd update <id> --claim`. The assignee is orch's instance id `orch-<12 hex>`, kept in `<data>/instance`, not the git user. A ticket that a person claimed (any other assignee) holds it against orch: orch skips it, logs `<id>: claimed by <assignee>, skipped` once and counts no attempt. `bd update <id> --assignee ""` frees it. After a crash, orch resets its own claims at the next start; tickets claimed by another orch instance are only listed.

## Dependencies order the work

`blocks` keeps a ticket out of `bd ready` until the other one is closed, and a question blocks the ticket it was asked for. `parent-child` builds a change's tree below its epic; `related` and `discovered-from` only link tickets for people. The [Dependency types](reference/labels.md#dependency-types) table has the rest, and [Ticket tree](architecture.md#ticket-tree) shows how a plan becomes one.

## Gate command field

A ticket's gate command (ADR-0082) is the Beads metadata key `test`, a plain string without the `TEST:` prefix. It takes precedence over the description: when the key is set, `TEST:` lines in the description are never read, so a quoted line there can no longer become the command.

- Set it with `bd update <id> --set-metadata test=<command>`.
- Show it with `bd show <id> --json`; it is `metadata.test` (a ticket without metadata has no `metadata` key).
- Remove it with `bd update <id> --unset-metadata test`.

A ticket without the field keeps working: the first description line that starts with the gate prefix is its command, as before. orch writes the field for the tickets it creates and, from the checked `test_commands` result field, for the tickets its planners create ([Result file](reference/result-file.md#test_commands)). If a write does not read back identically, or `bd` has no metadata support, orch writes the line into the description instead.

Agents see the command in a `## Gate command` section of their prompt, from either source. `orch doctor` checks that `bd` supports metadata and fails with `install bd 1.3.1 or later` when it does not.

## The passive JSONL

Beads keeps its issues in a local Dolt database. The `.beads/issues.jsonl` file next to it is a passive export for people and tools. orch never reads it and never writes it, and it reads tickets only through `bd`.
