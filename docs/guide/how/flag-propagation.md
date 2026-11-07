# Flag propagation
Features: `flag-propagation`

## What it does

Work that orch creates for a parent takes over the parent's urgency, so a batch of candidates does not lose its priority, its expedite mark or its release flag on the way to the change ticket. Nothing is lowered or removed: a carry only raises a priority, adds a mark or copies a flag.

| Created unit | Priority | Expedite mark | Release flag |
|---|---|---|---|
| Change ticket of a batch | the best (lowest number) priority of its open candidates, 2 when none is usable | goes right before the first marked candidate | copied from the first candidate that has it |
| Propose and plan tickets | the better of today's value (2, 1) and the change ticket's | the tree rule covers them | no |
| Planned tickets | raised to the change ticket's priority | the tree rule covers them | no |
| Archive, test-debt and resolution tickets | the change merge priority: the epic's priority, the best priority among the change's tickets, 0 when the change is expedited | the tree rule covers them | no |
| Bug batch epic | the best priority of its member bugs, 2 when none is usable | none needed | copied from the first member that has it |

A priority that is not a number from 0 to 4 is ignored.

## When it acts

On the pass after a unit is created: the creation is recorded as an event, and the loop applies the carry once per pass for every repo, after the spec sync and before dispatch. The archive, test-debt and resolution tickets are standing requests: while such a ticket is open, a later rise of the change's priority (the epic, a ticket of the change or an expedite mark) reaches it at the next pass. A request whose ticket is closed is dropped. The release flag is copied once, when the carry is applied.

## What you see

- `<ticket>: priority <old> -> <new> (from <parent>)` when a priority is raised.
- `<ticket>: release flag carried over from <id>` when the release flag is copied; with it the change merge starts a release as for a flag you set on the change ticket.
- `expedite: <candidate> -> change <ticket>` when the mark reaches the change ticket.
- `flags: <ticket> not carried: <why>; retried next pass` when a `bd` call fails; the request stays until it works. A repo without issue metadata logs `flags: <ticket> not carried: no issue metadata` and only the release flag is dropped.
- `orch release after <candidate>` on an open candidate says `<id>: a release starts after the change that takes it merges`.

## What you can decide

- There is no key: the feature is always on.
- To remove a carried release flag, run `orch release after --off <change ticket>`. Removing the flag from the candidate later does not remove it from the change ticket.
- To lower a priority that was carried, set it with `bd update`; orch never lowers one, and it raises it again only if the source is higher.
- `orch expedite` and `orch unexpedite` work as before, see [Dispatch order](dispatch-order.md).

## Details

[ADR-0145](../../adr/0145-flag-propagation.md). Related: [Change pipeline](change-pipeline.md), [Dispatch order](dispatch-order.md).
