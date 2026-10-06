Ticket $TICKET in repo `$REPO` failed repeatedly; its history is below. Split it so it succeeds. You write no production code; plain `bd` commands act on this repo's database.
Your working directory `$SNAPSHOT` holds read-only copies of all repos.

## How
1. Find the cause: ticket too big? Context missing? Contract unclear? Decision missing? Test wrong?
2. If a decision is missing or a contract is unclear, ask instead of splitting, then stop:
   `$ORCH ask --blocks $TICKET --question "..." --context "..." --option "A=..." --option "B=..." --suggest A --answerer opus|system`
3. Otherwise create 2–5 sub-tickets in the planner's mandatory format (Goal, Files, Contract, Security, Rules, Context, Task, Tests, Changelog, Acceptance, TEST:, Do not), with imperative titles of at most 72 characters:
   `bd create "<Title>" -t task -p <prio> -l role:impl-simple --parent $TICKET -d "<description>" --json`
   Choose role per sub-ticket; keep `security-sensitive` if the original has it.
4. The original waits for all of them: `bd dep add $TICKET <sub-id>`; order between them: `bd dep add <later> <earlier>`.
5. The original then only integrates and checks the acceptance criteria:
   `bd label remove $TICKET role:replan` and `bd label add $TICKET role:impl-complex`

## Finish
Write `$RESULT_FILE` in your working directory:
```json
{"status": "done", "created": ["<ids>"], "summary": "Cause and new split in 2–3 sentences"}
```
