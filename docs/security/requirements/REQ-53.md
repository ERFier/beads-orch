# REQ-53: (`$GATE_RESULT` from orch state only — *acceptance-gate*, ADR-0013 D5)

- Class: security
- Risks: R-36
- Blocks release: yes

## Requirement

`app.gate.gate_result(st)` MUST return exactly one of the three wordings of ADR-0013 Decision 5,
built only from `st["last_gate"]` (`command`, `commit[:7]`, `passed`, `rerun`). It MUST use the
rerun wording whenever `rerun` is true, and the no-gate wording when `last_gate` is missing, not a
dict, lacks a key, or has an empty `command`. The value MUST be passed to `render` as a keyword, so
`string.Template.safe_substitute` inserts it in one pass and `$NAMES` inside the command stay
literal. A prompt without `$GATE_RESULT` MUST render byte-identically to before.

Offline, `tests/test_prompts.py`:

Yes

## Security test cases

- (a) `TEST: pytest tests/test_a.py` passed at `abc1234…` → the prompt contains
      `pytest tests/test_a.py`, `abc1234` and "passed";
- (b) a rerun pass → the rerun wording;
- (c) `run_tests = false` → the no-gate wording;
- (d) `last_gate = "x"` or without `rerun` → the no-gate wording, no exception;
- (e) a `TEST:` line `pytest $TICKET $ORCH` → the rendered prompt contains the literal
      `$TICKET $ORCH` in the gate line;
- (f) a custom prompt without the placeholder → unchanged.
