# REQ-13: (refusal guard — *agent-confinement*)

- Class: security
- Risks: R-8, R-48, R-155
- Blocks release: yes

## Requirement

In `cli.main`, right after `C.load(find_config(...))` and **before** `load_plugins()`, the instance
lock and any write, the commands `run`, `plan`, `approve`, `answer`, `notify` and `spec` MUST exit 2
with the constant message "dispatcher commands are not available inside an agent run" when
`ORCH_AGENT_CONFIG` is set and `os.path.samefile(ORCH_AGENT_CONFIG, C.path)` is true; an `OSError`
from `samefile` means "not the same file". All other commands and every other workspace MUST work
unchanged. (f) *ADR-0035 (agent-confinement delta "Agent asks for a secret's source"):* `secret`
MUST be in `REFUSED_IN_AGENT_RUN`, so every action of `orch secret` (`set`, `check`, `list`, `rm`)
is refused the same way, printing
`orch secret: dispatcher commands are not available inside an agent run` to stderr, before any
keyring call, any read of an `ORCH_SECRET_*` or reference variable and any stdin read; `orch secret`
MUST NOT be part of `orch-agent`. (g) *Was REQ-79 (`orch unpause` is refused inside an agent run):*
`"unpause"` MUST be in `REFUSED_IN_AGENT_RUN`; inside the run's own workspace it MUST exit 2 with
the REQ-13 message before `load_plugins()` and any write. No `orch` or `orch-agent` command may
create or extend a pause. *(Amended by ADR-0030, beads-orch-wcsz.2: no command that runs inside an
agent run may create, extend or end a pause; `orch pause` is refused like `unpause`, REQ-187 (a).)*

Offline: with `ORCH_AGENT_CONFIG=<W>/orch.toml`:

Yes

## Security test cases

- (a) `orch approve x` and `orch run --once --config <W>/orch.toml` exit 2 with the message; the
      fake `bd` call log has no write, `state.json` and `orch.lock` are unchanged/absent, and a test
      plugin whose import writes a marker file left no marker;
- (b) the same through a **symlink** to `<W>/orch.toml` → refused;
- (c) `orch run --once` in a second temp workspace → runs normally;
- (d) `orch status` → prints W's status;
- (e) `ORCH_AGENT_CONFIG` naming a missing file → not refused;
- (f) e2e (`tests/e2e/test_req_refusal_guard.py`, one new parameter `secret`): `orch secret check`
      and `orch secret list` against W's `orch.toml` (and `set`/`rm` with a value on stdin) → exit 2
      with the refusal text; a fake `keyring` package on the child's `PYTHONPATH` that writes a
      marker file on import left no marker; the short-commands guard test passes unchanged.
- (g) *Was REQ-79:* Offline: with `ORCH_AGENT_CONFIG=<W>/orch.toml` and an active pause in `<W>`'s
      state: (a) `orch unpause` and `orch unpause anthropic` → exit 2 with the message, `state.json`
      byte-identical, a plugin import marker absent; (b) `orch status` → exit 0 and shows the pause;
      (c) `orch-agent --help` lists exactly `ask`, `backlog`, `result`; (d) without the variable
      `orch unpause anthropic` → exit 0, entry gone.
