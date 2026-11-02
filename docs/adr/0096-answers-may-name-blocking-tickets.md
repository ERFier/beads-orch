# ADR-0096: Answers may name blocking tickets

Status: Accepted · Date: 2026-11-02 · Ticket `beads-orch-g6he` · Builds on [ADR-0033](0033-shared-gate-failure.md) Decision 4 (replan `depends_on`); supersedes the note of decision `beads-orch-t1a1` that `process_answer` reads only `option`, `answer`, `general`, `escalate` and `reason`

## Context

On 2026-10-31 in container-engine, the answer to a question said ticket `0uek.13` "should have a blocking dependency" on task 3.1 and be run again from the integration branch. Nobody added the dependency, so orch started `0uek.13` again and it failed the same way; each retry would fail until the attempt limit set `needs-human`. The answer was text only, and orch reads no field of an answer that makes a ticket wait.

## Decision

1. The answerer's result gets an optional field `depends_on`: a list of at most 20 ticket ids. It has the meaning of the replan field: the ticket the question blocks waits for these tickets.
2. `kinds.process_answer` applies it after `record_answer` for an answer that does not escalate, and `_answer_stop` applies it too (limit-stop triage) before the counter reset. The field is ignored when `escalate` is true.
3. Validation is shared with the replan field (`kinds._apply_depends_on`): a list; `specs.clean_ids`; at most 20; not the ticket itself, an ancestor or a descendant; the id exists in the same database as the question; the ticket is not closed; no dependency cycle; `bd dep add <ticket> <id> --type blocks` with list arguments. A rejected id is logged with its reason and never fails the run.
4. Scope for answers: the id carries the blocked ticket's `change:` label, or has the same root epic (the id part before the first `.`). The replan keeps its change-label-only rule.
5. It is idempotent (decision `beads-orch-9lic`): an id the ticket already waits for is accepted without another `bd` call. The ticket's history gets `Answer <question id>: waits for X`.

## Consequences

- Additive and optional: no workspace migration; old results stay valid. `orch-agent result` already checks `depends_on` as a list of strings.
- The bundled `answerer.md` tells the answerer to name the ticket whenever its answer says "rerun after X merges".
- Security: ids are untrusted agent output and reach `bd` only as list arguments after the checks above (threat model, `depends_on` entry extended to the answer role).
- Rejected alternative: treating such answers as a replan request; a replan deletes the branch, uses `max_replans` and adds no dependency by itself.
