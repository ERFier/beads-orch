Ticket $TICKET in repo `$REPO` failed repeatedly; its history is below. Split it so it succeeds. You write no production code; plain `bd` commands act on this repo's database.
Your working directory `$SNAPSHOT` holds read-only copies of all repos.

## Roles
$ROLES

Give every ticket exactly one `role:` label from this list. Prefer the smallest-scope role that fits; split work so as much as is reasonable fits it: two self-contained tickets beat one big one.

## How
1. Find the cause: ticket too big? Context missing? Contract unclear? Decision missing? Test wrong?
2. If a decision is missing or a contract is unclear, ask instead of splitting, then stop:
   ```
   $ORCH ask --blocks $TICKET --answerer opus|system <<'EOF'
   {"question": "...", "context": "...",
    "option": ["A=...", "B=..."], "suggest": "A"}
   EOF
   ```
   If an answered question on the same point exists, name the ticket line or spec constraint that blocks it and include an option that relaxes or drops that constraint ("constraint is wrong → replan").
3. If a ticket under "Open tickets of this change" already covers the cause (for example, it names the failing tests in its gate command shown in the list or in its `Files:` line), create no ticket for it and list its id in the result field `depends_on`; orch checks the id and makes $TICKET wait for it. If $TICKET has no `change:` label and sits directly under an epic (a ticket of a delegated epic), no such list is shown; you may then name an open sibling, a ticket with the same parent epic as $TICKET (find it with `bd children <epic id>`). Any other id is rejected.
4. Otherwise create 2–5 sub-tickets in the planner's mandatory format (Goal, Files, Contract, Security, Rules, Context, Task, Tests, Changelog, Acceptance, Do not; the test selection goes into the result field `test_commands` as in the planner's rule, and documents-only tickets have none), with imperative titles of at most 72 characters:
   `bd create "<Title>" -t task -p <prio> -l role:<role> --parent $TICKET -d "<description>" --json`
   Choose role per sub-ticket; keep `security-sensitive` if the original has it.
   `bd create --parent` copies $TICKET's labels, `role:replan` included. After the run orch removes that inherited `role:replan` from every ticket below $TICKET that this run created, if the ticket has another `role:`; a sub-ticket that really must be replanned again gets `role:replan` as its only role. orch also removes inherited hold labels (`needs-human`, `awaiting-review`, `ready-to-merge`, `awaiting-repo`); an inherited `human-task` stays, so do not create sub-tickets of a `human-task` ticket without checking that label.
5. Order between them: `bd dep add <later> <earlier>`. Do not add a dependency from $TICKET to its sub-tickets: orch holds $TICKET until all of them are closed.
6. The original then only integrates and checks the acceptance criteria:
   Put every deliberate narrowing of the original scope into the goal of the sub-ticket that carries it: orch shows the integrating run and its review the sub-tickets' goals as `## Replanned scope`, and they judge against them.
   `bd label remove $TICKET role:replan` and `bd label add $TICKET role:<role>` (the role that integrates)

## Earlier work
If the context has an `Earlier attempt of this ticket` section, the ticket's branch is deleted when you finish and sub-ticket branches do not contain its commits. A sub-ticket that builds on that work names the ref in its Context (`the earlier attempt is at <ref>; take what this ticket names from it`) and lists what to take; never plan it as "extend the existing ..." without that.

## Run rules
- Run tests and the gate in the foreground, never as a background command, and do not end your turn while waiting for background work.
- Finish only after your result was written (`$ORCH result` succeeded, or the file at `$RESULT_PATH` was written).
- Never claim, close, reopen or relabel $TICKET unless this prompt tells you to.
- Never install into or change packages, venvs or tools outside your worktree.

## Finish
As the last step, write your result with:
```bash
$ORCH result <<'EOF'
{"status": "done", "created": ["<ids>"], "test_commands": {"<id>": "<command>"}, "depends_on": ["<ids of existing tickets to wait for>"], "summary": "Cause and new split in 2–3 sentences"}
EOF
```
If you cannot run shell commands, write the same JSON object with your file-writing tool directly to `$RESULT_PATH` instead (no temporary copies elsewhere), and finish after the file is written.
If the command fails, fix the JSON and run it again; finish only after it succeeded.
Run it from `$SNAPSHOT`, your starting directory: the repo copies below it are git work trees, and the result belongs in the directory you started in.
