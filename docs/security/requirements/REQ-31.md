# REQ-31: (merge gate selection — *acceptance-gate*, ADR-0011 D4)

- Class: security
- Risks: R-28
- Blocks release: yes

## Requirement

`run_gate(..., merge=True)`, called from `do_merge`, MUST run the repo's `test_command` whenever it
is non-empty, whatever the ticket's `TEST:` line says; only when `test_command` is empty MAY it run
the `TEST:` line; with both empty there is no merge gate. `gate_setup` MUST be composed in every
case. The attempt gate (`merge=False`) MUST keep today's selection (`TEST:` line, else
`test_command`). (e) *Was REQ-45 (attempt selection never narrows the merge gate):*
`app.gate.test_cmd(i, db, merge=False)` MUST return the ticket's `TEST:` line, else a non-empty
`attempt_test_command`, else `test_command`, else `""`. With `merge=True` it MUST NOT return
`attempt_test_command` in any case (unchanged: `test_command`, else the `TEST:` line, else `""`).
`Config.load` MUST reject a non-string `attempt_test_command` or `gate_rerun` and a non-boolean
`reuse_gate_results` with a `ConfigError` naming the key (exit 2 before any work); on reload the
error MUST be logged and the previous configuration kept (as REQ-32 (f)). (amended by ADR-0040) (d)
With a non-empty attempt check, `test_cmd(i, db, merge=False)` MUST return
`<check> && <selected command>`, and `""` when the selected command is `""`. With `merge=True` the
check MUST NOT appear in any case; the release gate, `run_command`, the rerun and the doctor probe
of the other keys MUST NOT get it either. Attempt selection, check included, never narrows the merge
gate. (amended by ADR-0061) (f) With `gate_rules`, the rules and their commands MUST come only from
the loaded `orch.toml`, and the changed paths only from `git diff` against the target orch computes
(`refs/heads/<target>` at a merge gate, `refs/heads/<merge_base>` at the attempt gate), never from
ticket text, the result file or a worktree file. Paths MUST only be compared with the globs and
logged after `one_line` (at most 200 characters), and MUST NOT reach a command, an argument or the
environment. Any changed path no rule of the stage covers, an empty change or a failed diff MUST run
the stage's command as without rules. At the attempt gate the ticket's `TEST:` line MUST win over
rules. The release gate MUST always run `test_command`. A gate whose command rules chose MUST NOT
run `gate_rerun`. Several chosen commands MUST be joined as `{ <c1>\n} && { <c2>\n}`.
(amended by ADR-0181, beads-orch-tis1u.2) Every "`TEST:` line" above reads "the ticket's gate
command", that is the value `app.gate.gate_command` returns; a description line is never one. (g)
*Field-only read:* `app.gate.gate_command(i)` MUST return the stripped string value of
`i["metadata"]["test"]` (surrounding backticks removed) or `None`, and MUST NOT read the
description, the notes or any other field: a line starting with `TEST:` (any case, any indentation,
after a fence, after U+2028 or CR, in the notes) is ordinary text, never run, never a gate-rule
condition, never a fix-candidate match, never shown in the `## Gate command` section. A non-string
value MUST mean "no gate command" (logged with the ticket id only, never the value). Every reader
(attempt gate, the merge gate's last fallback, gate rules, fix candidates, replan context, prompt
section) MUST take the command only through this accessor; no other module MAY parse a description
for `TEST:`. (h) *No description fallback on write:* `write_gate_command(db, tid, cmd)` MUST write
only metadata `test` (`bd update --set-metadata test=<cmd>` as one argv element, or `bd create
--metadata` for the proposal ticket) and read it back; it MUST NOT pass the command to
`--description`/`-d`/`--append-notes` or edit any description line. On `no metadata`, `write failed`
or `value did not read back` it MUST unset its own write (ADR-0179) and return that reason, and the
caller (plan step, propose step) MUST add `needs-human` and the note `Gate command not stored
(<reason>). …` to that ticket; the note MUST NOT contain the command (untrusted `test_commands`
text), the step MUST log `<tid>: gate command not stored (<reason>); held`, and neither the hold nor
a failing hold write MAY fail the step or stop the loop. A held ticket MUST NOT be dispatched while
`needs-human` is set. The proposal ticket's description MUST hold no gate line.

Offline flow:

Yes

## Security test cases

- (a) a ticket with `TEST: true` in a repo whose `test_command` is `false` → passes the attempt
      gate, is **not** merged at approve, comes back as a gate failure, base branch unchanged;
- (b) `test_command = ""` and `TEST: touch merge-marker` → the marker exists in the worktree after
      approve and the merge happens;
- (c) both empty → merges as today;
- (d) the attempt gate of (a) runs `true`, not `false` (a call spy or marker shows the `TEST:` line
      ran).
- (e) *Was REQ-45:* Offline, `tests/test_gitops.py` / `tests/test_config.py`: (a) the three attempt
      scenarios of the delta spec (`TEST:` line wins; no `TEST:` line → `attempt_test_command`;
      neither → `test_command`); (b) `merge=True` with
      `attempt_test_command = "pytest -m 'not e2e'"` and `test_command = "pytest"` → `pytest`; with
      `test_command = ""`, no `TEST:` line and `attempt_test_command` set → `""`; (c)
      `attempt_test_command = ["pytest"]`, `gate_rerun = 1`, `reuse_gate_results = "yes"` →
      `orch status` exits non-zero naming the key; the same values written during `orch run` →
      logged, old config kept. (amended by ADR-0040) (d) `attempt_check_command = "ruff check ."`,
      `test_command = "pytest"`: `merge=True` → `pytest`; attempt with
      `attempt_test_command = "pytest -m unit"` and no `TEST:` line →
      `ruff check . && pytest -m unit`; all commands empty → `""` (`test_req236_b_…`). (amended by
      ADR-0061)
- (f) Offline, `tests/integration/test_gate_rules.py`, the delta-spec scenarios: (a) "Hostile path
      name": a docs rule covers `docs/**` and the ticket adds `docs/$(touch pwned).md` → the docs
      rule's command runs, the gate command text holds no part of the path, and no file `pwned`
      exists (`test_req322_hostile_path`); (b) "Release stays full": a rule with `paths = ["**"]`
      and `stages = ["base"]` → the release gate runs `test_command` (`test_req323_release_full`);
      (c) "No rerun of a rule gate": `gate_rerun = "pytest --lf"` and a rule gate fails as a code
      failure → the rerun does not run and the gate fails (`test_req323_no_rerun`).

- (amended by ADR-0181) In (a)–(e), a ticket "with `TEST: <cmd>`" is a ticket whose metadata `test`
  is `<cmd>`. (g) Offline, unit
  `tests/unit/test_req_gate_command_field.py::test_req31_g_field_only_*`: descriptions `TEST: touch
  pwned`, `test: touch pwned`, `  TEST: x` indented, inside a ```` ``` ```` fence, after U+2028, and
  the same line in the notes, without metadata → `gate_command` returns `None` and `test_cmd(i, db)`
  returns the repo's attempt command; metadata `test` `true` with description `TEST: false` →
  `true`; metadata `test` `1` (a number) → `None` and a log line without the value; integration
  `tests/integration/test_req_gate_command_field.py::test_req31_g_line_never_runs`: a real attempt
  gate (fake `bd`) on a ticket whose only gate text is `TEST: touch pwned` → no `pwned` file, the
  journal's gate line names the attempt command; `test_cmd(..., merge=True)` with `test_command =
  ""` and only a description line → `""` (no merge gate from text); an AST unit test
  (`test_req31_g_single_accessor`) finds no `.startswith("TEST:")` call on a description anywhere
  under `src/beads_orch`. (h) Offline, integration
  `tests/integration/test_req_gate_command_field.py::test_req31_h_*` with the fake `bd` switches for
  no metadata, typed values and a failing `--set-metadata`: the return values `no metadata`, `write
  failed`, `value did not read back`; the fake `bd` call log has no
  `--description`/`-d`/`--append-notes` carrying the command and ends with `--unset-metadata test`
  after a mismatch; the ticket has `needs-human` and a note that does not contain the command
  (command `rm -rf zz-marker-zz`); the plan step and the propose step finish and the loop dispatches
  the next ticket but not the held one; unit
  `tests/unit/test_pipeline_proposal.py::test_req31_h_proposal_text_has_no_gate_line`:
  `proposal_text` holds no line starting with `TEST:` and the create argv carries `--metadata` with
  the validate command.
