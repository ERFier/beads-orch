# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0023-orch-doctor-and-check-registry.md` with design Decisions 1–6 and the rejected alternative (checks as hooks). Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0022 and states that doctor never writes to Beads, git or state.

## 2. Registry and preflight

- [ ] 2.1 Add `doctor.py` with `Check`, `Result`, `register` and `run` (Decision 1); a duplicate name raises at registration; an exception inside a check becomes a `fail` result.
  - Verify with tests in `tests/unit`: registration order kept, duplicate rejected, raising check reported as `fail` while the next check still runs, `only=` runs one check.
- [ ] 2.2 Move preflight's program resolution and gate-shell probe into registered checks (`programs`, `gate-shell`) and build `preflight.check` on them with unchanged output and exit code 2 (Decision 2).
  - Verify: the existing preflight tests pass unchanged.

## 3. Checks

- [ ] 3.1 Install check (Decision 3).
  - Verify with tests in `tests/integration` on a temporary `PATH`: a broken first `orch` fails and names both paths; two working `orch` scripts warn; an editable install warns.
- [ ] 3.2 Config, git and repo checks: Python version, config loads, git version, each repo is a git repository with its base branch, worktree and snapshot roots writable.
  - Verify with tests in `tests/integration` on temporary repos: missing base branch fails and names repo and branch; unwritable root fails.
- [ ] 3.3 `bd`, `openspec` and tool checks with version and login probes (Decision 4), as fixed argument lists with timeouts, output parsed only for a version pattern and the exit code.
  - Verify with tests against the fake `bd` and fake agent scripts: a missing program fails with the hint; a fake CLI reporting not logged in fails with the login hint; a CLI without a login subcommand warns `login status unknown`.
- [ ] 3.4 `--gate` and `--live` (Decision 5), both off by default.
  - Verify: an integration test where `gate_setup` activates a directory without the gate's first program fails `--gate` and names it; a test with the fake agent shows `--live` sends exactly one prompt per tool and none without the flag.
- [ ] 3.5 Windows checks: `PATH` order of Git `bin` and MSYS2, as warnings, active only on Windows.
  - Verify: unit tests with a patched platform and `PATH`.

## 4. Command line

- [ ] 4.1 Add `orch doctor [--gate] [--live] [--list] [--only NAME]` with the output and exit codes of the spec.
  - Verify: an e2e test on the fixture workspace exits 0 with only `ok` lines (fakes on `PATH`), and exits 1 after removing the fake agent from `PATH`.
- [ ] 4.2 Help texts for every public subcommand and argument, a current description and the flow epilog; a unit test that walks the parser (Decision 6).
  - Verify: the test fails for an argument added without help and passes for the full parser; `orch --help` lists `plan`, `run`, `approve` and `status`.
- [ ] 4.3 `orch completion bash` and the hidden `orch __complete <kind>` (Decision 6).
  - Verify with tests in `tests/integration`: the script contains every subcommand; `__complete questions` lists two open question ids from a prepared data directory; outside a workspace it prints nothing and exits 0; values are printed, never evaluated (an id containing `$(...)` is printed literally).

## 5. Docs

- [ ] 5.1 README: `orch doctor`, completion install (`source <(orch completion bash)`), a Windows section with the known pitfalls and WSL2; `docs/development.md` and `docs/extending.md` (registering a check from a plugin); `changelog.d/+orch-doctor.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment; the README command list matches `orch --help`.

## 6. Integration

- [ ] 6.1 Run the merge gate command and `openspec validate orch-doctor --strict`.
  - Verify: both pass on the integration branch.

## Workflow follow-up

- After archive, close `beads-orch-cz3`, `beads-orch-p55` and `beads-orch-4om`, and note on `beads-orch-xfl` that its remote-access check can register with the doctor.
- Run `orch doctor --gate` on this devcontainer after installing the release, and record the result in the next statistics snapshot.
