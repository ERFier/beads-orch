# REQ-12: (scrubbed agent environment — *agent-confinement*)

- Class: security
- Risks: R-8, R-48, R-155
- Blocks release: yes

## Requirement

Only `run_agent` MAY pass `scrub`. With it, `util.sh` MUST remove `ORCH_CONFIG`, `VIRTUAL_ENV`,
`PYTHONHOME` and `PYTHONPATH`; drop every `PATH` entry that resolves (`realpath`, `normcase` on
Windows) to `sysconfig.get_path("scripts")` or to `$VIRTUAL_ENV/bin` (`Scripts`); prepend
`<data_dir>/bin`; keep every other variable and the order of the other `PATH` entries; then apply
`extra_env`, which MUST contain `ORCH_AGENT_CONFIG` (resolved config path), `ORCH_DB`,
`ORCH_TICKET`, `BEADS_DIR` and a fresh `ORCH_RUN_ID`, and MUST NOT contain `ORCH_CONFIG` or
`PYTHONPATH`. The `PYTHONPATH` the wrapper pins (REQ-15, ADR-0009) is set inside the wrapper process
only and MUST NOT reach the agent's environment. The gate and `bd` calls MUST NOT be scrubbed. (d)
*ADR-0035 (agent-confinement delta "Secret variables in orch's environment"):* after `extra_env`,
the agent's environment MUST also lack every `ORCH_SECRET_*` variable and every `env` name of a
reference in the loaded config (`secrets.child_env_drop`, REQ-205), also when `extra_env` passes
one, while `HOME` and every other variable stay. This drop is not `scrub`: it applies to the gate
and `bd` too (REQ-205 (a)), so (c) still holds for `VIRTUAL_ENV`. (e) *Was REQ-76 (strategy
environment cannot touch orch's keys):* `run_agent` MUST build the agent's extra environment as
`strategy.env()` filtered, then `bd_env(db)`, then the `ORCH_*` values, so orch's keys win. The
filter MUST drop, and log once per strategy and key, every key that is `PATH`, `BEADS_DIR`,
`ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME` or `PYTHONPATH`, or starts with `ORCH_`, so REQ-12 holds
whatever a strategy returns. `claude-code` MUST return exactly
`{"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}`, `generic` `{}`.

Offline:

Yes

## Security test cases

- (a) unit on `scrub_env` with `VIRTUAL_ENV=/w/.venv`,
      `PATH=/w/.venv/bin:<scripts dir>:/usr/bin:/opt/x`, `ORCH_CONFIG`, `PYTHONPATH`, `PYTHONHOME`
      and `FOO=1` → result has none of the four variables, `PATH` = `<data>/bin:/usr/bin:/opt/x`,
      `FOO=1` kept;
- (b) flow test with an env-dumping fake agent → same, in particular no `PYTHONPATH` key even when
      orch itself runs from `PYTHONPATH`, plus `ORCH_AGENT_CONFIG` equals the resolved `orch.toml`
      and `ORCH_RUN_ID` parses as a UUID4 that differs between two runs;
- (c) the gate in the same flow still sees `VIRTUAL_ENV`;
- (d) unit (`tests/unit/test_req_agent_env.py`, the extension of `test_req12_a_scrub_env_unit` named
      by secrets task 3.2, or `test_req12_d_…`) through `sh`'s environment with
      `ORCH_SECRET_NTFY_URL=a`, `NTFY_TOKEN=b`, `HOME=/h` and
      `ntfy_token = { secret = "ntfy-token", env = "NTFY_TOKEN" }` bound → `HOME=/h` kept, neither
      `ORCH_SECRET_NTFY_URL` nor `NTFY_TOKEN`, also when both are passed in `extra_env`.
- (e) *Was REQ-76:* Offline flow, env-dumping fake agent and a test strategy returning
      `{"ORCH_DB": "x", "ORCH_RESULT_FILE": "/tmp/x/.orch-result.json", "BEADS_DIR": "/tmp", "PYTHONPATH": "/evil", "ORCH_CONFIG": "/evil.toml", "PATH": "/x", "FOO": "1"}`:
      (a) the agent sees orch's `ORCH_DB`, `ORCH_RESULT_FILE` and `BEADS_DIR`, no `PYTHONPATH` or
      `ORCH_CONFIG`, a `PATH` that starts with `<data_dir>/bin`, and `FOO=1`; the log names the
      dropped keys; (b) a `claude-code` fake tool → `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`;
      `generic` → absent.
