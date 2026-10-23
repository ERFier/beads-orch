# Design

## Context

- ADR-0028 gives a ticket merge into a change's integration branch the scope `integration`. That scope runs `integration_test_command`; in this repo it is `pytest` with `--orch-affected`. orch writes the changed paths (`git diff --name-only` against the target) into the file named by `ORCH_GATE_CHANGED`. `tests/affected.py` decides which integration and e2e modules to keep. Unit tests and items outside the three tiers are never deselected (REQ-175 (d)).
- `select_affected` returns `None` (keep everything) unless every path is a `.py` path under `src/beads_orch` or `tests/{unit,integration,e2e}`. It does the same for suspicious entries, `conftest.py`/`__init__.py`, and a deleted source file. The ADR-0028 amendment of `beads-orch-g2f5` adds the CLI-driving modules when the CLI import closure changes.
- So a ticket that writes only an ADR, an OpenSpec change, a changelog fragment or the README runs the whole integration and e2e tiers: 495–531 s against 35–39 s for code tickets of the same change (proposal, Why).
- Tests reach repository files in two ways:
  - Most tests build temporary repos (`workspace` fixture, `tmp_path`). A `docs/` or `openspec/` path inside those repos is test data, not a file of this checkout.
  - The rest locate the checkout from their own `__file__`, either directly (`Path(__file__).resolve().parents[2]`, `Path(cli.__file__)`) or through `tests.conftest.TESTS` or a `ROOT` imported from another test module.
- Of the second group, only `tests/integration/test_extending.py` reads a documentation path: `towncrier build --draft` reads `changelog.d/`, and the test also reads `CHANGELOG.md`. Unit tests that read `docs/` or `README.md` always run.

## Goals / Non-Goals

**Goals:**
- A ticket whose changed paths are only documentation paths runs ruff, the unit tier and the integration or e2e modules that read those paths, nothing else.
- No integration or e2e test that reads a changed file of the checkout is deselected, now or after new tests are added.
- Every everything-selected case of REQ-175 keeps selecting everything.

**Non-Goals:**
- Changing `orch`, `orch.toml`, the full gate or the attempt gate.
- Narrowing the selection for prompts, templates, `orch.toml`, `pyproject.toml`, `scripts/` or test infrastructure.

## Decisions

### 1. A fixed class of documentation paths

A changed path is a documentation path when all of these hold:
- it passes the existing entry checks: not empty, not absolute, no `..` segment, no backslash, no U+FFFD;
- it either has at least two segments and its first segment is `docs`, `openspec` or `changelog.d`, or it is a single segment ending in `.md` (a Markdown file at the repository root).

`select_affected` accepts a change when every path is a documentation path or a path `_acceptable` accepts today. A documentation path adds no source module, no changed test file and no CLI-closure change. It only adds the readers of Decision 2. A change of documentation paths only therefore returns `frozenset()` when no reader matches. An empty selection already exits 0 (`test_empty_affected_selection_exits_zero`).

The class covers the paths the candidate names and nothing that a shipped file or test infrastructure lives under:
- `src/beads_orch/prompts/**` and every other non-Python file under `src/` are not documentation paths. The fake agent recognises roles by the prompts' first lines, so a prompt change keeps selecting everything.
- `.md` files below the root outside the three folders are not documentation paths either, for example `tests/fakes/README.md` or `src/beads_orch/templates/*.md`.

A deleted or renamed documentation path is still a documentation path. A deleted source path keeps returning `None` as today.

Rejected: a pattern list in `orch.toml` or another configuration file. That would make the selector read a second file (REQ-175 (a) limits it to the changed-paths file), and the list belongs to this repo's harness, not to orch.
Rejected: every non-`.py` path outside `src/` and `tests/`. That would also narrow `orch.toml`, `pyproject.toml` and `scripts/`, which integration tests read.

### 2. Readers are a checked table, not a search

`tests/affected.py` holds one table that maps each integration or e2e module locating the checkout to the documentation path prefixes it reads. For example `"tests/integration/test_extending.py": ("changelog.d/", "CHANGELOG.md")` and `"tests/integration/test_config_roles_reload.py": ()`. A prefix ending in `/` matches every path below it. Any other prefix matches only that exact path. For every changed documentation path, `select_affected` keeps each listed module that has a matching prefix and still exists.

A unit test parses `tests/integration` and `tests/e2e` of the checkout with `ast`. A module counts as locating the checkout when one of these holds:
- it uses the name `__file__` or an attribute `__file__`;
- it imports `TESTS` from `tests.conftest`;
- it imports `ROOT` from any `tests.…` module.

The test asserts that the set of such modules equals the table's keys. A new test that reads the checkout fails this unit test until someone lists it, with `()` if it reads no documentation path. A removed test fails it until its entry is removed. The test cannot see what a module reads, so the reviewer of the change that adds a module judges its entry. That is the same trust ADR-0028 Decision 7 puts in coverage review.

Rejected: keeping every module that locates the checkout for any documentation path. That keeps about 25 modules, among them e2e process tests (`test_lock.py`, `test_preflight.py`, `test_req_gate_shell.py`), and gives up much of the saving for files they never read.
Rejected: finding readers by string search for `docs`, `openspec` or `README` in test sources. Most such strings name files in temporary repos, and `towncrier` reads `changelog.d/` without the test naming it.

### 3. Requirements and the threat model follow

REQ-175 (b) in `docs/security/threat-model.md` says that `select_affected` returns `None` for any path outside the two Python patterns. It gains "and the documentation paths of the ADR-0028 amendment (docs-only-gate)". Its test column gets the documentation cases. The GS22 row's list of everything-selected cases changes the same way. The risk does not change for these reasons:
- A documentation path cannot hide a code change: a mixed change still selects by its code paths.
- The full `test_command` still runs before anything reaches a base branch (REQ-169 (b)).
- An agent that writes a test reading `docs/` from the checkout must list it in the table, or the unit tier fails.

ADR-0028 gets the section "Amendment (docs-only-gate): documentation paths select only their readers", in the form of the `beads-orch-g2f5` amendment.

## Risks / Trade-offs

- [A test reads a documentation path in a way the table does not record, for example through a subprocess that runs in the checkout] → The guard catches every module that locates the checkout. Its entry is reviewed. The full gate at the change merge runs every test.
- [A documentation path matters to a test only indirectly, for example a docs file that a future `src` module reads at runtime] → No such dependency exists today; `src/beads_orch` reads only its own package data. A future one makes that module a reader, which the reviewer lists. The change merge's full gate is the backstop (R-128, accepted).
- [The table goes stale when a module stops reading a documentation path] → The only cost is that the module still runs for that path: slower, never less safe.

## Migration Plan

Nothing to migrate. The change touches only this repo's test harness, tests and docs. Rollback means reverting `tests/affected.py`.

## Open Questions

(none)

## Measurements

Task 4.1. Measured on 2026-10-23 on one machine (devcontainer on WSL2, Linux 6.18.54.1-microsoft-standard-WSL2, 12 CPUs), the four runs back to back, each pass one foreground command.

**Trees.** `develop` is a clean copy (`git archive develop | tar -x -C /tmp/m9/dev`, commit `e6d6d58`). The change branch is the worktree of `beads-orch-9fth.5`, which holds the selector and the readers table (tickets 9fth.1 to 9fth.4). Each run used the gate setup of `orch.toml` for its tree: `. ~/.venvs/beads-orch-gate/bin/activate && export PYTHONPATH=<tree>/src` (the venv provides pytest-xdist 3.8.0).

**Changed-path files** (NUL-separated, `ORCH_GATE_CHANGED`):
- (a) `docs/adr/0028-gate-scope-and-test-debt.md`
- (b) (a) plus `changelog.d/+x.added.md`

**Commands.** The `integration_test_command` of `orch.toml` unchanged, with `ORCH_GATE_SCOPE=integration`, `ORCH_GATE_CHANGED=<file>` and a temporary `ORCH_GATE_REPORT` directory. Its pytest commands ran as two separate commands, the first one including the `ruff` part, and the wall times are summed:

```
ruff check . && ruff format --check .
python -m pytest -q -n auto -m "not serial" --orch-affected --junitxml="$ORCH_GATE_REPORT/par.xml"
python -m pytest -q -m serial --orch-affected --junitxml="$ORCH_GATE_REPORT/serial.xml"
```

**Wall time.**

| Tree | Paths | Parallel pass incl. ruff, s | Serial pass, s | Total wall s |
|---|---|---|---|---|
| change branch | (a) | 86.7 | 9.9 | 96.6 |
| change branch | (b) | 24.3 | 3.1 | 27.4 |
| develop | (a) | 492.2 | 56.5 | 548.7 |
| develop | (b) | 542.4 | 118.1 | 660.5 |

**Counts.** "Marker" is deselection by `-m`; "selector" is deselection by `--orch-affected`. Collected: 5014 tests on the change branch, 4988 on `develop` (the difference is the tests of tickets 9fth.1 to 9fth.4). Under `-n auto` the summary line does not report the marker deselection. On `develop` (no selector) the marker counts come from `pytest --collect-only -m ...`. On the change branch `tests/conftest.py` registers its collection hook with `tryfirst=True`, so `--orch-affected` filters first and `-m` then only deselects from what the selector kept. A standalone `--collect-only -m ...` run gives the unfiltered marker counts (24 serial, 4990 not serial) and cannot supply the actual marker deselection after the selector; the change-branch counts are therefore: selector deselected = collected minus the selected set of the (a) or (b) list (2575 and 2571), marker deselected = the part of the remaining selected set that `-m` removes (0 for the parallel pass, 2439 and 2443 for the serial pass). No run had a failure or error.

| Tree | Paths | Pass | Passed | Failed | Skipped | XFailed | Selected | Marker deselected | Selector deselected |
|---|---|---|---|---|---|---|---|---|---|
| change branch | (a) | parallel | 2438 | 0 | 0 | 1 | 2439 | 0 | 2575 |
| change branch | (a) | serial | 0 | 0 | 0 | 0 | 0 | 2439 | 2575 |
| change branch | (b) | parallel | 2442 | 0 | 0 | 1 | 2443 | 0 | 2571 |
| change branch | (b) | serial | 0 | 0 | 0 | 0 | 0 | 2443 | 2571 |
| develop | (a) | parallel | 4954 | 0 | 9 | 1 | 4964 | 24 | 0 |
| develop | (a) | serial | 23 | 0 | 1 | 0 | 24 | 4964 | 0 |
| develop | (b) | parallel | 4954 | 0 | 9 | 1 | 4964 | 24 | 0 |
| develop | (b) | serial | 23 | 0 | 1 | 0 | 24 | 4964 | 0 |

**Integration and e2e files run** (from the junit reports; the tests of the selected set, by tier):

| Tree | Paths | unit | integration | e2e | Integration/e2e files |
|---|---|---|---|---|---|
| change branch | (a) | 2439 | 0 | 0 | none |
| change branch | (b) | 2439 | 4 | 0 | `tests/integration/test_extending.py` only |
| develop | (a) | 2413 | 1741 | 834 | every integration and e2e file |
| develop | (b) | 2413 | 1741 | 834 | every integration and e2e file |

**Result.** Both acceptance expectations hold: on the change branch (a) runs no integration or e2e test and (b) runs only `tests/integration/test_extending.py` from those tiers; on `develop` both paths lists select every test. Measured wall seconds of a docs-only integration gate: (a) 96.6 s against 548.7 s, a saving of 452 s; (b) 27.4 s against 660.5 s, a saving of 633 s. The saving for (a) agrees with the proposal's "most of the ~500 s". The runs were not repeated: the change-branch (a) parallel pass (86.7 s for 2439 unit tests) took far longer than the same pass for (b) (24.3 s for the same unit tests), and the `develop` (b) times exceed those of (a) although both select the same tests, so single-run noise on this machine is large (tens of seconds up to about a minute) and the figures are to be read as orders of magnitude, not as precise values. The selector was not changed.

**Environmental failures.** None occurred in these runs: the two known environmental failures, `tests/integration/test_req_agent_env.py::test_req12_b_agent_env_and_c_gate_env` and `tests/e2e/test_flow.py::test_agent_runs_in_scrubbed_environment` (a real `bd` in `/usr/local/bin` shadowing the fake, `beads-orch-5ca`), passed on `develop` here.

**OpenSpec.** `openspec validate docs-only-gate --strict` ran after this section was written and printed `Change 'docs-only-gate' is valid`.
