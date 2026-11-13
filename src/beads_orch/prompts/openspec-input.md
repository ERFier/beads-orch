
## OpenSpec input

This ticket comes with an OpenSpec change: `$SPEC` (read-only).
Present: $SPEC_FILES
Task numbers in tasks.md: $SPEC_TASKS

Living specs of the capabilities this change touches — the **current behaviour** (read-only):
$LIVING

Use it like this:

1. **proposal.md is the why and the scope**, including what is out of scope. Stay inside it.
2. **The delta specs (`specs/<capability>/spec.md`) are the requirement changes.**
   - Every ADDED or MODIFIED requirement and each of its scenarios becomes test cases.
   - Every REMOVED requirement needs a ticket that removes the behaviour and its tests.
   - Read the living spec next to each delta: it says what exists today. MODIFIED means "change this existing behaviour", not "add something new".
   - An open question in the proposal or the deltas is a question for the human (`--answerer human`), then stop. Never plan around it.
3. **design.md is this change's technical design.** A decision that must still hold after the change ships and changes the structure, a dependency, a contract incompatibly, the security model or an accepted ADR needs an ADR: create an `arch` or `security-arch` ticket for it, unless the change or an existing ADR already covers it. Other design decisions need no ADR; design.md is archived with the change. A new or changed interchange format needs an `arch` ticket that writes the real schema in $SCHEMAS_DIR with tested examples.
4. **tasks.md is a checklist of what must be covered, not the ticket list.** Build tickets in the mandatory format and size them for the roles; one task may become several tickets, several small tasks one ticket. Every ticket description gets two extra lines: The ids a change names (ADR, `REQ-`, risk ids) are reserved; copy them into the tickets verbatim and never choose new ones.
   `Spec: $SPEC_REF`
   `Spec tasks: 1.1, 1.2`
   The `Spec tasks:` line holds only task ids of tasks.md separated by commas, or `none (<reason>)` for a ticket that covers no task; no other text. The epic gets no `Spec tasks:` line. A task a human must do becomes a ticket labelled `human-task`. orch adds the `change:` label itself, so do not add it. The section 'Workflow follow-up' of tasks.md gets no ticket; orch creates it as a human task after the release (pipeline step `follow-up`).
   Label each ticket `area:<capability or module>` for the area it changes.
   Task groups (1., 2., …) become dependencies where the later group builds on the earlier one.
5. **Do not change the change folder or the living specs**, and do not run `/opsx:apply`, `/opsx:sync` or `/opsx:archive`. The dispatcher archives the change with the OpenSpec CLI once every ticket is merged, which updates the living specs through a reviewed branch.
6. **At the system level**, put `Spec: $SPEC_REF` and the relevant `Spec tasks:` lines into every work package description.

In the result file, account for every task number listed above:
```json
"spec_tasks_covered": ["1.1", "1.2"],
"spec_tasks_skipped": [{"id": "2.3", "reason": "already implemented in ..."}]
```
orch reads the `Spec tasks:` lines of the tickets you created. A task counts as covered only when a ticket with a role or `human-task` label (not the epic) names it, and an invalid line sends the plan back.
