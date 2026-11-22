# REQ-77: (one result path; `ORCH_RESULT_FILE` is checked before any write — *agent-result*, ADR-0015 D5, ADR-0017 D1; amended by beads-orch-8ws.2)

- Class: security
- Risks: R-46, R-52, R-53
- Blocks release: yes

## Requirement

`agents.result_path(cwd)` (`Path(cwd).resolve() / RESULT_NAME`) MUST be the only place that builds
the run's result path. `run_agent` MUST use `str(result_path(cwd))` for `ORCH_RESULT_FILE`, for the
unlink before each actual run (first run and rerun) and for the read after it, and MUST read only
that path, never the variable or a path from any text. The prompt's `$RESULT_PATH` (REQ-94) and the
rerun messages' `{path}` (REQ-70) are the same string. With the variable non-empty,
`agentcli.result_target` MUST require an absolute path whose base name is `.orch-result.json` and
whose parent is an existing directory. Otherwise it MUST exit 2 with
`orch-agent result: ORCH_RESULT_FILE <reason>`, which does not contain the value, and create, change
or truncate no file. With the variable unset or empty, the git top-level rule applies. (i) *Was
REQ-94 (`$RESULT_PATH` is orch's value and is filled before ticket text):* Each of the four `render`
call sites that start an agent run (`process_work`, `process_review`, `process_answer`,
`_process_meta` for plan and replan) MUST pass `RESULT_PATH=str(agents.result_path(cwd))` for the
same `cwd` it passes to `run_agent`. `render` MUST NOT have a default for `RESULT_PATH`. The
placeholder MUST be filled during template substitution, **before** the ticket context, the question
and the blocked ticket are appended; nothing appended after `render` may be substituted.
`$RESULT_FILE` keeps its value `.orch-result.json`.

Offline, `tests/test_agentcli.py` + flow:

Yes

## Security test cases

- (a) `rel/.orch-result.json`, `<tmp>/result.json`, `<tmp>/.orch-result.json.bak`,
      `<tmp>/missing/.orch-result.json` and `<tmp>/file-not-dir/.orch-result.json` → exit 2, stderr
      names the variable and not the value, an existing `<tmp>/.orch-result.json` is byte-unchanged
      and no file is created;
- (b) empty value → the file lands at the git top level of the cwd;
- (c) a plan run whose fake agent `cd`s into a repo copy below the snapshot root before
      `orch-agent result` → processed as done;
- (d) the path is a symlink to `<tmp>/t` → afterwards a regular file, `t` unchanged (REQ-17 (g));
- (e) a work run whose ticket description contains `$RESULT_PATH=<tmp>/x` and whose env-dumping fake
      agent writes a valid result to its `ORCH_RESULT_FILE` → the dumped value equals
      `str(result_path(worktree))` and the path named in the prompt's finish section, the result is
      processed as done, and `<tmp>/x` does not exist;
- (f) a fake agent that writes a valid result only to `<tmp>/other/.orch-result.json` → classified
      `unfinished`, that file is never read (it is still there and unchanged afterwards);
- (g) a `cwd` reached through a symlinked directory → the dumped value is the resolved path, and a
      stale `.orch-result.json` placed there before the run is gone when the agent starts;
- (h) `agents.result_path` monkeypatched to return `<tmp>/elsewhere/.orch-result.json` → the dumped
      `ORCH_RESULT_FILE`, the pre-run unlink (a stale file there is gone) and the read (a result the
      fake writes there is used) all follow it, which proves one source.
- (i) *Was REQ-94:* Offline, `tests/test_prompts.py` + flow with the fake agent dumping its prompt
      and environment: (a) every bundled prompt rendered through each call site contains no literal
      `$RESULT_PATH`, and every result-writing prompt contains the absolute path; (b) a work and a
      review run → the value is `<worktree>/.orch-result.json` resolved; an answer and a plan run →
      `<snapshot root>/.orch-result.json` resolved; in each case it equals the run's dumped
      `ORCH_RESULT_FILE`; (c) a ticket description, and for an answer run a question, containing
      `$RESULT_PATH=<tmp>/x` and `${RESULT_PATH}` → the prompt holds both strings literally in the
      appended context, the finish section and `ORCH_RESULT_FILE` name the run's own path, the read
      path is unchanged (REQ-77 (e)), and `<tmp>/x` does not exist; (d) unit: `render(rc, db)` of a
      bundled prompt without `RESULT_PATH` keeps the literal `$RESULT_PATH` (no default).
