# How orch uses Beads

orch keeps no ticket store of its own. Every ticket, question, review and finding is an issue in a Beads database, and every `bd` call goes through one module, `beads.py`. This page follows the path from a repo to its tickets; the sections it links to hold the details.

## One database per repo

Each repo in `orch.toml` has its own Beads database, and the loop reads them one after the other, the system repo first. Dispatch ordering applies within each repo, and repos are considered in configured order, so an earlier repo can take precedence over a later one. In single-repo mode the one database plays both levels. See [Flow](architecture.md#flow) for the loop and its single-repo mode.

## Roles decide who works on a ticket

A ticket without a `role:` label is never dispatched; the label routes it to a role of `orch.toml`, and the role names the tool and the prompt. [Prompt reference](reference/prompts.md) lists the bundled prompts, and [Role catalog and cross-family reviews](architecture.md#role-catalog-and-cross-family-reviews) explains how roles pair up.

## Holds keep orch away from a ticket

A hold is a label that orch reads before it picks a ticket: `needs-human`, `awaiting-review`, `ready-to-merge` and `awaiting-repo`. An open sub-ticket also holds its parent. The [Label reference](reference/labels.md#labels) lists each label with who sets it and what you may change by hand. orch restores a hold or role label that an agent changed during its run ([Agent contract](architecture.md#agent-contract)).

## Dependencies order the work

`blocks` keeps a ticket out of `bd ready` until the other one is closed, and a question blocks the ticket it was asked for. `parent-child` builds a change's tree below its epic; `related` and `discovered-from` only link tickets for people. The [Dependency types](reference/labels.md#dependency-types) table has the rest, and [Ticket tree](architecture.md#ticket-tree) shows how a plan becomes one.

## The passive JSONL

Beads keeps its issues in a local Dolt database. The `.beads/issues.jsonl` file next to it is a passive export for people and tools. orch never reads it and never writes it, and it reads tickets only through `bd`.
