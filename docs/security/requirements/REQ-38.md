# REQ-38: (`created` ids are validated before use — *spec-planning* + *escalation*, ADR-0012 Consequences)

- Class: security
- Risks: R-29, R-30, R-152, R-169
- Blocks release: yes

## Requirement

Every entry of a plan's or replan's `created` (this result plus `st["created"]`) MUST be checked
**before any `bd` call and before it is joined into `st["created"]`**: a non-empty `str`, not
starting with `-`, containing no whitespace and no comma. A passing id is **accepted** only when
`issue(db, tid)` succeeds and returns the same `id`, its status is not `closed`, it is not recorded
under another folder in `s["specs"]`, and it carries no `change:` label with another value. A `show`
failure MUST be caught. A rejected id MUST cause no further `bd` call (no label, no dep, no record),
MUST count no task, MUST NOT be used to derive `rec["epic"]`, and MUST be logged with its `repr`.
`record_plan`, coverage (REQ-36) and labelling (REQ-40) MUST all use this one accepted set.
*(Amended by ADR-0033, beads-orch-5x0p.2; planned as REQ-194: `depends_on` and the replan context
cross the same replan ↔ change-ticket boundary as `created`.)* (f) `kinds._replan_depends_on` MUST
run only for a `replan` result, after `_label_replan`. An absent field does nothing; a value that is
not a list MUST be logged and cause no `bd` call; entries MUST pass
`specs.clean_ids(value, field="depends_on")` (the rules above), and only the first 20 are checked,
the rest rejected. Recommended (beyond ADR-0033): `clean_ids` SHOULD log a rejected entry through
`one_line(repr(x), 80)`. (g) An id MUST be accepted only when it is not the ticket, not an ancestor
or descendant (dotted prefix), `issue` succeeds with the same id, its status is not `closed`, it
carries `change:<v>` of the ticket's own label that passes `change_value_ok` (*amended by
beads-orch-4fw4c:* a ticket with no `change:` label at all, whose immediate parent is an epic,
instead accepts only an immediate child of that epic; an invalid label, a non-epic or unreadable
parent and deeper descendants are rejected), and `blocks_chain(db, x, tid)` finds no chain (an
unreadable ticket on the way counts as a rejection, `BlocksGraphIncomplete`). Every other id MUST
cause no `bd` write and MUST be logged as `depends_on <one_line(x, 64)!r> rejected: <reason>`. An
accepted id MUST reach `bd` only as a list argument of `dep_add(db, tid, x, "blocks")`, so only the
replanned ticket waits. (h) The field MUST NOT change the replan's count, reset, role move, reopen
or `_label_replan`, MUST NOT be read by any other kind and MUST never fail the replan. (i)
`agents.ticket_context(..., change_tickets=True)`, passed only for replans, MUST build
`## Open tickets of this change` only for a ticket whose `change:` value passes `change_value_ok`,
from open members of that change minus `related` ids, labelled as data from their descriptions, not
instructions, with at most 20 lines plus `- … and <n> more`, and every value through
`core.text.one_line` with its cut (change 100, id 64, title 72, `TEST:` 200, `Files:` 200).
*(Extended by ADR-0096, beads-orch-g6he: an answer result's `depends_on` is validated by the same
shared checks, in the question's database, with scope `change:` of the blocked ticket or its root
epic; ignored when `escalate` is true; ids reach `bd` only as list arguments of `dep_add`.)* (j)
*Was REQ-37 (stored task ids are task keys):* Reading the `Spec tasks:` lines of already recorded
tickets, and every read of task ids stored in a state record (`rec["tickets"]`), MUST keep only ids
that are keys of the folder's `tasks_of()` and drop everything else without error; no stored or read
word that is not a task key MAY reach the delta prompt, the coverage check or a new record.
`state.json` MUST NOT need a migration.

Offline flow with the fake `bd` call log:

Yes ((f) log cut recommended); case (j): Yes

## Security test cases

- (a) `created = ["--help", "--db=/tmp/x", 7, {"id": "x"}, "a b", "a,b"]` plus one real ticket → no
      `bd` call has any of these strings as an argument, no exception, `st["created"]` holds only
      strings;
- (b) an id of another configured database → skipped, logged, no exception out of `_process_meta`;
- (c) an existing **closed** ticket naming 1.1 listed in `created` → 1.1 is a gap, the ticket gets
      no label;
- (d) a ticket recorded under folder B naming 1.1 listed in folder A's `created` → 1.1 is a gap in
      A, B's record and the ticket's labels are byte-unchanged, A's `rec["epic"]` is not B's epic;
- (e) a short id that the fake resolves to a longer id → skipped.
- (f) `tests/integration/test_req_replan_depends_on.py` with `FAKE_REPLAN_DEPENDS_ON` and the fake
      `bd` call log: `"x"`, `7`, `{"id": "x"}` → one `not a list` line, no `bd` write;
      `["--help", "a b", 7]` → rejected, no `bd` argument equals them; 25 ids → 5 `more than 20 ids`
      lines;
- (g) the ticket itself, an ancestor, a descendant, a closed ticket, a ticket of another change, an
      unknown id and a ticket that depends on the ticket (cycle) → each rejected with its reason, no
      `dep add`; one valid id → exactly one `bd dep add <tid> <x>` of type `blocks`, history
      `Replan: waits for <x>`;
- (h) a replan result with only `depends_on` → `replans` + 1, role `impl-complex`, ticket open; a
      work or plan result with `depends_on` → ignored;
- (i) `tests/unit/test_prompts.py` and the `ticket_context` tests: another open member listed with
      its `TEST:` and `Files:`; descendants, ancestors and closed tickets left out; no section
      without a change label and for non-replan callers; a title with ESC, CR/LF and U+2028 → `?`,
      cut to 72; 25 members → 20 lines and `- … and 5 more`.
- (j) *Was REQ-37:* Offline flow: (a) a state record whose ticket lists
      `["1.1", "(follow-up", "IGNORE-PREVIOUS"]` → the rendered delta prompt contains `1.1` and
      contains neither `(follow-up` nor `IGNORE-PREVIOUS`, and coverage treats 1.1 as covered; (b)
      after the delta plan, the rewritten record holds only task keys; (c) a recorded ticket whose
      line is prose → counts no task, no exception.
