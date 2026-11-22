# REQ-47: (skip only on an exact match — *acceptance-gate*, ADR-0013 D2 + Amendment)

- Class: security
- Risks: R-34
- Blocks release: yes

## Requirement

`run_gate` MUST skip a gate only when all hold: the repo's `reuse_gate_results` is not `false`;
`st["gate_ok"]` is a dict whose `tree` and `fingerprint` are strings equal to the current tree id
and fingerprint (REQ-46); the current tree id was computed with `git add -A` + `git write-tree` in
this worktree **before** any gate process starts; and, at merge, that tree id equals
`git rev-parse HEAD^{tree}` of the worktree. The decision MUST use nothing else: no ticket text,
result file or file content. A skip MUST log
`<tid>: gate skipped, passed on <commit> with the same tree and command`, MUST start no gate process
and MUST return `(True, "", "code")`. A missing or malformed record, a failing
`git add`/`git write-tree`, or a merge tree that differs from `HEAD^{tree}` MUST mean "run the
gate", never an exception. (h) *Was REQ-46 (gate fingerprint):* `gate_fingerprint(setup, command)`
MUST be the SHA-256 hex of `json.dumps([*C.gate_shell, setup, command])`, with `setup` `""` when
unset, computed from exactly the values the run passes to the gate shell. It MUST hash the JSON
**list**, never a concatenation, so that no two different `(gate_shell, setup, command)` triples
share an input. A record whose fingerprint differs MUST NOT cause a skip. (amended by ADR-0040) (d)
At an attempt gate with a check, `command` MUST be the composed text `<check> && <command>` that
`test_cmd` returns, so a changed, added or removed check changes the fingerprint; without a check
the fingerprint MUST equal the one before ADR-0040. (i) *Was REQ-48 (record written only after an
own green run):* `run_gate` MUST write `st["gate_ok"]` only after a first run that exited 0, with
the tree id computed before that run (REQ-47) and that run's fingerprint, `command` from the
selected gate command, `rerun: False`, and `commit` only from `git rev-parse HEAD` (filled after
`commit_all` at an attempt, the worktree `HEAD` at merge). It MUST NOT write or change the record
after a rerun pass, a failure, a timeout, a setup failure or a skip; a failure MUST leave an older
record unchanged. At an attempt it SHOULD also compute the tree after the green run and write no
record when it differs from the tree before the run (gate artefacts), so the record's commit always
holds the recorded tree. (j) *Was REQ-252 (the per-run temp dir keeps gate reuse working):* The temp
dir MUST lie outside the gate's worktree, and its path MUST NOT enter the command text, `gate_setup`
or the fingerprint.

Offline flow with a fake gate that appends a line to a counter file per run:

Yes; case (i): Yes ((d) recommended); case (j): Yes

## Security test cases

- (a) merge gate passes, merge refused for a dirty main checkout, checkout cleaned, `orch approve`
      again → one merge-gate run in total, the skip line names the earlier commit, the ticket is
      merged;
- (b) a base-branch commit between the two approves → the gate runs;
- (c) `reuse_gate_results = false` → both gates run;
- (d) `state.json` with no `gate_ok`, `gate_ok = "x"`, `gate_ok` without `fingerprint`,
      `gate_ok.tree = 7` → the gate runs, no exception;
- (e) `gate_tree` returns `None` (monkeypatched failing `git`) → the gate runs and no record is
      written;
- (f) an untracked, non-ignored file added between two gates → the gate runs; only an ignored file
      changed → skipped (pins the documented boundary, R-34);
- (g) at merge, an untracked non-ignored file in the worktree (tree ≠ `HEAD^{tree}`) → the gate runs
      and no record is written.
- (h) *Was REQ-46:* Offline, `tests/test_gitops.py`: (a) changing any element of `gate_shell`,
      `gate_setup` or the command changes the fingerprint; (b) `setup="a", command="b c"` and
      `setup="a b", command="c"` give different fingerprints, and so do
      `gate_shell = ["bash", "-lc"]` and `["bash -lc"]`; (c) flow: a full gate passes, `gate_setup`
      is changed in `orch.toml`, `orch approve` → the fake gate's run counter goes up. (amended by
      ADR-0040) (d) two fingerprints that differ only in the check differ; with no check the
      fingerprint equals today's; flow: an attempt gate passed, `attempt_check_command` changed,
      next attempt gate on the same tree → runs
      (`tests/integration/test_req_gate_reuse.py::test_req236_…`).
- (i) *Was REQ-48:* Offline: (a) a fake gate failing on its first call with `gate_rerun` set →
      passes on rerun, `st` has no `gate_ok`, and the next gate of the ticket on the same tree runs
      (counter); (b) a green run writes a record; then a different tree fails → the record is
      byte-identical to before; (c) timeout and setup failure → no record; (d) recommended: a gate
      that writes an untracked, non-ignored file → no record, the merge gate runs.
- (j) *Was REQ-252:* Offline, integration `tests/integration/test_req_gate_temp.py::test_req252_…`:
      two gates on the same tree get different `TMPDIR`s, record equal tree ids and fingerprints,
      the third is reused (not run), the tree id and `git status` are unchanged.
