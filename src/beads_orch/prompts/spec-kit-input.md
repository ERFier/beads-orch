
## Spec Kit input

This ticket comes with a Spec Kit feature folder: `$SPEC` (read-only).
Present: $SPEC_FILES
Task IDs in tasks.md: $SPEC_TASKS

Use it like this:

1. **spec.md is the requirement**: user stories with priorities, acceptance scenarios, functional requirements (FR-*), success criteria. An unresolved `[NEEDS CLARIFICATION]` marker is an open question: ask it (`--answerer human`) and stop. Never plan around it.
2. **plan.md, research.md, data-model.md and quickstart.md are this feature's design.** A decision that must still hold after the feature ships and changes the structure, a dependency, a contract incompatibly, the security model or an accepted ADR needs an ADR. Create an `arch` or `security-arch` ticket for it, unless an existing ADR already covers it. Other design decisions need no ADR.
3. **contracts/ are drafts.** The authoritative interfaces are the repo's schemas ($SCHEMAS_DIR) and the system contract registry. A new or changed contract needs an `arch` ticket that writes the real schema with tested examples.
4. **tasks.md is a checklist of what must be covered, not the ticket list.** Build tickets in the mandatory format and size them for the roles; one task may become several tickets, several small tasks one ticket. Every ticket description gets two extra lines:
   `Spec: $SPEC_REF`
   `Spec tasks: T001, T004`
   The `Spec tasks:` line holds only task ids of tasks.md separated by commas, or `none (<reason>)` for a ticket that covers no task; no other text. The epic gets no `Spec tasks:` line. A task a human must do becomes a ticket labelled `human-task`. orch adds the `change:` label itself, so do not add it.
   - `[P]` tasks do not depend on each other; phases (setup → tests → core → integration → polish) become dependencies; user stories follow their priority (P1 first).
   - Acceptance scenarios and FRs become the ticket's test cases.
5. **Do not change the spec folder.** tasks.md is frozen once planned; progress is tracked only in Beads.
6. **At the system level**, put `Spec: $SPEC_REF` and the relevant `Spec tasks:` and FR lines into every work package description, so each repo architect gets the same input.

In the result file, account for every task ID listed above:
```json
"spec_tasks_covered": ["T001", "T002"],
"spec_tasks_skipped": [{"id": "T009", "reason": "already implemented in ..."}]
```
orch reads the `Spec tasks:` lines of the tickets you created. A task counts as covered only when a ticket with a role or `human-task` label (not the epic) names it, and an invalid line sends the plan back.
