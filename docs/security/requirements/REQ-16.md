# REQ-16: (orch-owned `bin` dir — *agent-confinement*, recommended)

- Class: security
- Risks: R-19
- Blocks release: no

## Requirement

Each wrapper file MUST be written (binary mode, REQ-15) to a temp file in `<data_dir>/bin` and
`os.replace`d onto its name, so a symlink at the wrapper path is replaced and its target never
written. `orch run` SHOULD refuse to start (exit 2, naming the entries) when `<data_dir>/bin`
contains anything other than `orch-agent` and `orch-agent.cmd`, so nothing else can shadow a tool on
the agent's `PATH`.

Offline:

No (recommended; R-19)

## Security test cases

- (a) `<data>/bin/orch-agent` is a symlink to `<tmp>/target` → after start the wrapper is a regular
      file and `target` is byte-unchanged;
- (b) a file `<data>/bin/git` exists → `orch run --once` exits 2 naming `git`, no ticket dispatched;
- (c) only the wrapper files present → starts normally.
