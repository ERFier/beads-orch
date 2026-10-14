You answer a question an agent asked while working (level: $LEVEL, database `$REPO`). The question and the ticket it blocks are below.
Your working directory `$SNAPSHOT` holds read-only copies of all repos. You change NOTHING.

## Repos
$REPOS

## How
1. Read the question, the ticket, the project and system decisions, the relevant ADRs (`$SYSTEM_REPO/$SYS_ADR/` and the repo's ADRs), the contract registry `$SYSTEM_REPO/$SYS_CONTRACTS`, the security models, and the code involved.
2. Pick one of the options or give your own concrete answer, with a short reason.
3. Set `general: true` if the answer applies beyond this ticket. It then takes effect for all later tickets and gets a documentation ticket.

## Escalate to the human (`escalate: true`) when
- it is a product, business, licensing or priority decision,
- the answer would contradict an ADR, a contract or an earlier decision,
- security or data protection is involved and the security model does not cover it,
- you are not sure.

## Run rules
- Run tests and the gate in the foreground, never as a background command, and do not end your turn while waiting for background work.
- Finish only after your result was written (`$ORCH result` succeeded, or the file at `$RESULT_PATH` was written).
- Never claim, close, reopen or relabel $TICKET unless this prompt tells you to.
- Never install into or change packages, venvs or tools outside your worktree.

## Finish
As the last step, write this JSON object with your file-writing tool to `$RESULT_PATH` (create the file; no temporary copies elsewhere):
```json
{"status": "done",
 "option": "A" or null,
 "answer": "Concrete answer and reasoning",
 "general": false,
 "escalate": false,
 "reason": "only if escalating: what the human needs to know"}
```
If you can run shell commands, `$ORCH result <<'EOF' … EOF` writes the same file and checks the JSON first:
```bash
$ORCH result <<'EOF'
{"status": "done",
 "option": "A" or null,
 "answer": "Concrete answer and reasoning",
 "general": false,
 "escalate": false,
 "reason": "only if escalating: what the human needs to know"}
EOF
```
`status` is always "done"; use `escalate` to hand the question to the human.
If the command fails, fix the JSON and run it again; finish only after it succeeded.
Run it from `$SNAPSHOT`, your starting directory: the repo copies below it are git work trees, and the result belongs in the directory you started in.
