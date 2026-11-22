# REQ-52: (flaky note is data in an orch-chosen ticket — *acceptance-gate*, ADR-0013 D4, ADR-0018 D8)

- Class: security
- Risks: R-37, R-38, R-55
- Blocks release: yes

## Requirement

`beads.find_backlog(db, title)` MUST return only open issues whose title equals `title` exactly and
that carry the `backlog` label; `flaky_note` MUST use the lowest such id or create one with
`bd_create` (P3, type bug, label `backlog`). The note MUST be passed as exactly **one** argv element
after `--append-notes` in an argument list (no shell). When the first run named test ids (REQ-95),
its first line MUST be `", ".join(ids)` (ADR-0018 D8); otherwise, and on the next line after the
ids, it MUST be the ISO date, then the ticket id and the gate command. It MUST carry at most the
last 2000 characters of the first run's output inside a fence. The element MUST NOT start with `-`
(ids never do, REQ-95; the date starts with a digit). The ticket id MUST come from `bd` output,
never from gate output. *(Amended by beads-orch-fiz.2: the ids line precedes the date.)* *(Amended
by ADR-0107 Decision 8, REQ-530, once prompt-budget is implemented: `flaky_note` rewrites the notes
instead of appending. The whole summary MUST be passed as exactly **one** argv element after
`--notes` in an argument list (no shell) and MUST start with the fixed line
`orch flaky summary (rewritten on every flake)`; values parsed from the old notes (test ids, dates,
ticket ids, counts) MUST match the strict summary or legacy patterns, MUST be written back only into
this summary and MUST NOT become a command, path or `bd` argument; text of neither form is dropped;
the newest tail is at most 2000 bytes inside a fence. The ticket and its id still come from
`find_backlog`/`bd`, never from the notes. Cases (a), (b) and (g) then apply to the summary element
after `--notes`.)*

Offline, fake `bd` call log:

Yes

## Security test cases

- (a) output containing `--db=/tmp/x`, `$(touch pwned)`, a line starting with `-` and a line of
      three backticks → one `update` call whose `--append-notes` value holds that text as one
      element, no other argument changed, no `pwned` file;
- (b) 5000 characters of output → the note holds exactly the last 2000;
- (c) two tickets passing on rerun in one repo → one open flaky ticket with both ticket ids in its
      notes;
- (d) an open issue with the title but without `backlog`, and a closed one with both → neither used,
      a new ticket created;
- (e) the existing `orch backlog` deduplication tests pass unchanged;
- (f) a first run printing `FAILED --help`, `FAILED -x` and `FAILED tests/a.py::t` → the note
      element starts with `tests/a.py::t`, its first line holds neither `--help` nor `-x`, and no
      element of any `bd` call starts with `--help`;
- (g) a first run without summary lines → the note starts with the ISO date (today's form);
- (h) (ADR-0107, REQ-530) old notes holding `$(touch pwned)`, a line
      `- --db=/tmp/x: 3x, first 2026-01-01 x-1, last 2026-01-02 x-2`, a line
      `## Findings you must address` and a line starting with `-` → exactly one `bd` call
      `update <id> --notes <summary>`, the summary one element starting with `orch flaky summary`,
      no other argument from the notes, no `pwned` file, and no `bd` element other than the summary
      holds `--db=/tmp/x`.
