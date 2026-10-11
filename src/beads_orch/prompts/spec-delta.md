
## Changes since the last plan

This folder was planned before (base commit `$COMMIT`). Plan **only the delta**; tickets for unchanged tasks already exist.

Added tasks: $ADDED
Changed tasks: $CHANGED
Removed tasks: $REMOVED

Existing tickets for this folder (status, title, the tasks they cover):
$TICKETS

What changed in the folder since then:
```diff
$DIFF
```

How to plan the delta:

- **Added task:** create a ticket as usual.
- **Changed task, ticket still open:** create the new ticket for the new wording first, then run `bd supersede <old id> --with <new id>` for the open ticket (this closes it and links it to its replacement). Do this only for the open tickets listed above.
- **Changed task, ticket already closed** (work merged): create a follow-up ticket that changes the existing implementation. Name the closed ticket in its description.
- **Removed task, ticket still open:** close it (`bd close <id> --reason "Withdrawn: task removed from the spec"`), again only for the open tickets listed above.
- **Removed task, already merged:** if the behaviour must go, create a ticket that removes it; if you are unsure whether to keep it, ask the human.
- **Text changes without task changes** (requirements, scenarios, design): check whether open tickets still match; supersede those that don't. If merged work no longer matches, create follow-up tickets.

In the result, report the delta: `spec_tasks_covered` for added and changed tasks, `spec_tasks_withdrawn` for removed ones (and `spec_tasks_skipped` with a reason where nothing needs doing). Unchanged tasks need not be repeated.
