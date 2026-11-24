# REQ-95: (test ids are bounded, display-only text — *acceptance-gate*, ADR-0018 D7, D8, REQ-6, AGENTS.md "Agent output is untrusted data")

- Class: security
- Risks: R-55, R-129, R-130, R-150, R-210, R-215
- Blocks release: yes

## Requirement

`services.gate.gate_test_ids(out)` MUST be the only source of test ids. It MUST match lines with
`^(FAILED\|ERROR) (\S+)` (multiline). It MUST keep a captured id only when it fullmatches
`[A-Za-z0-9_./:\[\]-]{1,200}` **and does not start with `-`** (beyond ADR-0018's text; pytest node
ids never do). It MUST return at most 10 ids, in order of appearance and without duplicates, and
MUST run in time linear in the output, stopping after the tenth accepted id. Ids MUST only be shown
and stored: in the finding
(`Acceptance gate failed (<cmd>). Failing tests: <ids>. Reproduce with: <cmd>.` before the tail;
without ids the `Failing tests:` sentence is left out), the history, the log line and `tests=` of
REQ-51, and the first line of the flaky note (REQ-52). They MUST NEVER be executed, form or start
their own argv element, select tests for the rerun (REQ-49 (b)), be used as a path, or be used as a
format string. *(Amended by ADR-0033, beads-orch-5x0p.2; planned as REQ-193.)* (h)
`services.gate.finding_test_ids(why)` MUST read only the first line of `why`, keep only ids that
`_ID_OK` fullmatches and that do not start with `-`, at most 10, and run in time linear in that
line. (i) `gitops.shared_failure_fix`, `path_tokens`, `files_paths` and `test_line` MUST do no I/O.
The failing ids and the `TEST:` and `Files:` text of other tickets MUST only be compared as
whole-token strings (at most 100 tokens per candidate) and MUST NEVER be executed, form or start an
argv element, be opened as a path or be used as a format string; a candidate's `TEST:` line MUST
NEVER be run (the one executed text stays each ticket's own `TEST:` line in its own gate). (j)
`gitops._shared_fix` MUST make exactly one git call,
`git diff --name-only --no-renames -z refs/heads/<target>...refs/heads/<branch> --` as an argument
list, with `<target>` = `ticket_base` and `<branch>` = `st["branch"]` or `branch_name(i)`; a
non-zero exit MUST route the failure as before. The chosen id MUST reach `bd` only as one list
argument of `dep_add(db, tid, fix, "blocks")`, and only when it came from `change_members` of the
ticket's own `change:` label that passes `change_value_ok`, is not `related` to the ticket and does
not depend on it (`depends_transitively`, `True` at the limit). Recommended (beyond ADR-0033): a
candidate id that starts with `-` SHOULD be skipped. (k) (ADR-0175 D4, REQ-750) The base-gate bug
MUST be created by one `bd create` call as an argument list with title
`Full gate fails on <base> at <short sha>` (base from configuration, short sha from orch's
`rev-parse`), type `bug`, priority 1, label `base-gate` and no `test` metadata. The failing test ids
MUST come only from `gate_test_ids` of the base gate's output, and the counted ticket ids only from
orch's `base_gate.<db>.since` (at most 50, each fullmatching `_ID_OK` and not starting with `-`).
(beyond ADR-0175, the REQ-174 (a) and REQ-559 pattern) Both MUST reach the description only inside
an escaped `json.dumps(..., ensure_ascii=True, sort_keys=True)` block in a fence, so no line of the
description starts with `TEST:` after `strip().upper()`. No id MUST become a command, an argument of
its own or a path.
(amended by ADR-0181) In (i), "the `TEST:` text" of another ticket is its gate command from
`gate_command` (metadata `test`), compared as tokens only; "each ticket's own `TEST:` line" reads
"each ticket's own metadata `test`"; a description `TEST:` line is neither compared nor run (REQ-31
(g)).

Offline, `tests/test_gitops.py` unit + flow with a fake gate and a `Popen` spy:

Yes ((j) leading `-` skip recommended)

## Security test cases

- (a) output ending with `FAILED tests/test_a.py::test_x - AssertionError` and
      `ERROR tests/test_b.py::test_y` → `["tests/test_a.py::test_x", "tests/test_b.py::test_y"]`,
      and the finding names both before the tail;
- (b) ids `$(touch pwned)`, `a;b`, `x\x1b[2J`, `a=b`, `--help`, `-x`, `tést`, and one of 201
      characters → all dropped; `t[1-2]` and `a/b.py::C::t` kept;
- (c) 15 distinct ids → the first 10; the same id twice → once; a `FAILED` that is not at line start
      → ignored;
- (d) non-pytest output → `[]`, the finding has the command, `Reproduce with:` and the tail, no
      `Failing tests:`;
- (e) `"FAILED " + "a" * 10**6` and 10**6 lines `FAILED x` → each within 2 s of CPU time, results
      `[]` and `["x"]`;
- (f) flow: a failing gate printing `FAILED tests/t.py::test_a` and `FAILED $(touch pwned)` → no
      `pwned` file, and no argv element of any later subprocess of the attempt (gate rerun, `git`,
      `bd`) equals or starts with `tests/t.py::test_a`;
- (g) the history entry holds the ids before the tail and stays ≤ 1500 characters.
- (h) `tests/unit/test_shared_failure.py`: a first line
      `Acceptance gate failed (c). Failing tests: a.py::t, $(touch x), -x, tést. Reproduce with: c.`
      → `["a.py::t"]`; ids only on the second line → `[]`; 15 ids → 10; a first line of 10**6
      characters → within 2 s;
- (i) with a `subprocess.Popen` and `open` spy: candidates
      `TEST: $(touch pwned) tests/e2e/test_pause.py` and
      `Files: --upload-pack=x, ../../etc/passwd, tests/e2e/test_pause.py` → the match is returned,
      no subprocess, no file opened, no `pwned`; a path that is only a prefix of a token → no match;
      a description of 10**6 characters with 10**5 tokens → at most 100 tokens, within 2 s;
- (j) `tests/integration/test_req_shared_gate_failure.py` with `util.git` and `bd` call recorders:
      exactly one `diff` call in that form; `git diff` failing → sent back as today; the
      `bd dep add` call has the fix id as its own argument; a candidate that depends on the ticket →
      sent back;
- (k) `tests/integration` with the fake `bd` call log: a base gate whose output has `FAILED TEST:x`,
      `FAILED $(touch pwned)` and `FAILED tests/unit/test_a.py::test_x` → one `bd create` call whose
      title, type, priority and labels are as stated, whose description lists `TEST:x` and
      `tests/unit/test_a.py::test_x` only inside the JSON block, `app.gate.test_cmd` of the created
      issue equals the repo's command, and no file `pwned` exists.

- (amended by ADR-0181) (i) the candidate's text `$(touch pwned) tests/e2e/test_pause.py` is its
  metadata `test`; the same text only as a description `TEST:` line → no match from it.
