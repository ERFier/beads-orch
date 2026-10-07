# Tester — beads-orch

- Tests are offline: temporary git repos, `tests/fakes/bd` (a JSON-file Beads) and `tests/fakes/agent` (recognises roles by the prompt's first line). Never a real model or a real Beads database.
- The fake `bd` exists in two forms: `tests/fakes/bd` is the Python reference implementation and `tests/fakes/bd-go` is the native Go implementation. When the fake needs a new behaviour, extend both together, rebuild the binaries with `python tests/fakes/bd-go/build.py`, and the parity test (`tests/test_fake_bd.py`) enforces that they stay identical.
- Flow behaviour goes into `tests/test_flow.py` through the `workspace` fixture and the `orch` subprocess; extension points into `tests/test_extending.py`.
- Cover failure paths: missing or malformed result files, red gates, merge conflicts, hooks that raise, unknown kinds, questions without answers.
- When the fake needs a new behaviour, extend it minimally and keep it recognising roles only by the first prompt line.
