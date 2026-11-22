# REQ-11: (prompt hides the install — *agent-confinement*)

- Class: security
- Risks: R-8
- Blocks release: yes

## Requirement

`C.orch_cmd` MUST be the constant `orch-agent`, and no rendered bundled prompt MAY contain
`sys.executable`, the string `-m beads_orch`, the installed package directory or `$VIRTUAL_ENV`.

Offline: render every bundled prompt with a loaded test config → each contains `orch-agent` where it
contained `$ORCH`, and none contains `sys.executable`, `-m beads_orch`,
`str(Path(beads_orch.__file__).parent)` or the value of `VIRTUAL_ENV` set for the test.

Yes

## Security test cases

